"""Графический интерфейс EVE Market Analyzer на стандартном Tkinter."""

import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, simpledialog, ttk
from typing import Any

from .auth import DEFAULT_REDIRECT_URI, EveSso
from .market import (
    ITEMS_FILE,
    REGION_NAME,
    UNKNOWN_LOCATION,
    LocationInfo,
    MarketOrder,
    OrderQuote,
    find_item,
    find_solar_system,
    get_item_orders,
    load_items,
    save_item,
)


class MarketAnalyzerApp:
    """Главное окно для поиска цен и управления списком предметов."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("EVE Market Analyzer")
        self.root.geometry("1450x720")
        self.root.minsize(950, 550)

        self.item_name = tk.StringVar()
        self.origin_system = tk.StringVar()
        self.quantity = tk.StringVar(value="1")
        self.status = tk.StringVar(value="Готово к работе")
        self.quote_summary = tk.StringVar(
            value="Введите предмет и количество, чтобы рассчитать цену партии."
        )
        self.sso_status = tk.StringVar()
        self.sso = EveSso()

        self._configure_style()
        self._create_widgets()
        self._update_sso_status()

    def _configure_style(self) -> None:
        """Настроить единый внешний вид стандартных элементов Tkinter."""
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", rowheight=28, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        style.configure("Title.TLabel", font=("Segoe UI", 18, "bold"))

    def _create_widgets(self) -> None:
        """Создать поле поиска, кнопки, таблицу и строку состояния."""
        main_frame = ttk.Frame(self.root, padding=16)
        main_frame.pack(fill="both", expand=True)

        ttk.Label(
            main_frame,
            text="EVE Market Analyzer",
            style="Title.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            main_frame,
            text=f"Актуальные ордера региона {REGION_NAME}",
        ).pack(anchor="w", pady=(0, 14))

        controls = ttk.Frame(main_frame)
        controls.pack(fill="x", pady=(0, 12))

        self.entry = ttk.Entry(
            controls,
            textvariable=self.item_name,
            font=("Segoe UI", 11),
        )
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda _event: self.search_item())

        self.search_button = ttk.Button(
            controls,
            text="Найти цены",
            command=self.search_item,
        )
        self.search_button.pack(side="left", padx=(8, 0))

        self.add_button = ttk.Button(
            controls,
            text="Добавить в мои предметы",
            command=self.add_item,
        )
        self.add_button.pack(side="left", padx=(8, 0))

        self.view_button = ttk.Button(
            controls,
            text="Моё избранное",
            command=self.view_my_items,
        )
        self.view_button.pack(side="left", padx=(8, 0))

        route_controls = ttk.Frame(main_frame)
        route_controls.pack(fill="x", pady=(0, 12))
        ttk.Label(
            route_controls,
            text="Ваша солнечная система:",
        ).pack(side="left")
        self.origin_entry = ttk.Entry(
            route_controls,
            textvariable=self.origin_system,
            width=28,
            font=("Segoe UI", 10),
        )
        self.origin_entry.pack(side="left", padx=(8, 0))
        self.origin_entry.bind("<Return>", lambda _event: self.search_item())
        ttk.Label(
            route_controls,
            text="(точное английское название, например Jita; можно оставить пустым)",
        ).pack(side="left", padx=(8, 0))

        ttk.Label(route_controls, text="Количество:").pack(side="left", padx=(18, 0))
        self.quantity_entry = ttk.Entry(
            route_controls,
            textvariable=self.quantity,
            width=12,
            font=("Segoe UI", 10),
        )
        self.quantity_entry.pack(side="left", padx=(8, 0))
        self.quantity_entry.bind("<Return>", lambda _event: self.search_item())

        auth_controls = ttk.Frame(main_frame)
        auth_controls.pack(fill="x", pady=(0, 12))
        ttk.Label(auth_controls, textvariable=self.sso_status).pack(side="left")
        self.login_button = ttk.Button(
            auth_controls,
            text="Войти через EVE Online",
            command=self.login_sso,
        )
        self.login_button.pack(side="left", padx=(12, 0))
        self.logout_button = ttk.Button(
            auth_controls,
            text="Выйти",
            command=self.logout_sso,
        )
        self.logout_button.pack(side="left", padx=(8, 0))

        ttk.Label(
            main_frame,
            textvariable=self.quote_summary,
            padding=(8, 8),
            relief="groove",
            justify="left",
        ).pack(fill="x", pady=(0, 12))

        columns = (
            "item",
            "side",
            "price",
            "volume",
            "minimum",
            "range",
            "jumps",
            "station",
            "security",
            "daily_volume",
        )
        self.table = ttk.Treeview(main_frame, columns=columns, show="headings")
        headings = {
            "item": "Предмет",
            "side": "Ордер",
            "price": "Цена, ISK",
            "volume": "Доступно",
            "minimum": "Мин. объём",
            "range": "Диапазон Buy",
            "jumps": "Прыжков",
            "station": "Станция / локация ордера",
            "security": "Безопасность",
            "daily_volume": "Объём за вчера",
        }
        widths = {
            "item": 180,
            "side": 80,
            "price": 120,
            "volume": 110,
            "minimum": 100,
            "range": 90,
            "jumps": 80,
            "station": 360,
            "security": 105,
            "daily_volume": 120,
        }
        for column in columns:
            self.table.heading(column, text=headings[column])
            self.table.column(column, width=widths[column], anchor="w")

        self.table.tag_configure("sell", background="#eaf6ea")
        self.table.tag_configure("buy", background="#eaf1fb")

        scrollbar = ttk.Scrollbar(
            main_frame,
            orient="vertical",
            command=self.table.yview,
        )
        self.table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)

        ttk.Label(
            main_frame,
            textvariable=self.status,
            relief="sunken",
            padding=6,
        ).pack(fill="x", pady=(10, 0))

        self.entry.focus_set()

    def _run_in_background(
        self,
        operation: Callable[[], Any],
        on_success: Callable[[Any], None],
        working_message: str,
    ) -> None:
        """Выполнить сетевую операцию без зависания графического окна."""
        self._set_busy(True, working_message)

        def worker() -> None:
            try:
                result = operation()
            except RuntimeError as error:
                self.root.after(0, self._show_error, str(error))
            except Exception as error:  # Защита GUI от непредвиденного сбоя.
                self.root.after(0, self._show_error, f"Неожиданная ошибка: {error}")
            else:
                self.root.after(0, on_success, result)
            finally:
                self.root.after(0, self._set_busy, False, "Готово к работе")

        threading.Thread(target=worker, daemon=True).start()

    def _set_busy(self, is_busy: bool, message: str) -> None:
        """Заблокировать кнопки на время запросов и обновить статус."""
        state = "disabled" if is_busy else "normal"
        for button in (
            self.search_button,
            self.add_button,
            self.view_button,
            self.login_button,
        ):
            button.configure(state=state)
        logout_state = (
            "normal"
            if not is_busy and self.sso.has_session
            else "disabled"
        )
        self.logout_button.configure(state=logout_state)
        self.status.set(message)

    def _show_error(self, message: str) -> None:
        """Показать понятное диалоговое окно с ошибкой."""
        messagebox.showerror("EVE Market Analyzer", message)

    def _clear_table(self) -> None:
        """Удалить прежние результаты из таблицы."""
        self.table.delete(*self.table.get_children())

    def _insert_order(
        self,
        item_name: str,
        side: str,
        order: MarketOrder,
        locations: dict[int, LocationInfo],
        jump_counts: dict[int, int],
        security_statuses: dict[int, float],
        previous_day_volume: int,
    ) -> None:
        """Добавить один рыночный ордер в визуальную таблицу."""
        location_id = int(order.get("location_id", 0))
        values = (
            item_name,
            side,
            f"{float(order.get('price', 0)):,.2f}",
            f"{int(order.get('volume_remain', 0)):,}",
            f"{int(order.get('min_volume', 1)):,}",
            order.get("range", "—") if side == "Buy" else "—",
            jump_counts.get(location_id, "—"),
            locations.get(location_id, (UNKNOWN_LOCATION, None))[0],
            (
                f"{security_statuses[location_id]:.1f}"
                if location_id in security_statuses
                else "—"
            ),
            f"{previous_day_volume:,}",
        )
        tag = "sell" if side == "Sell" else "buy"
        self.table.insert("", "end", values=values, tags=(tag,))

    def search_item(self) -> None:
        """Найти предмет и показать пять лучших Sell и Buy ордеров."""
        entered_name = self.item_name.get().strip()
        entered_system = self.origin_system.get().strip()
        if not entered_name:
            self._show_error("Введите точное английское название предмета")
            return
        try:
            quantity = int(self.quantity.get().strip())
            if quantity <= 0:
                raise ValueError
        except ValueError:
            self._show_error("Количество должно быть целым числом больше нуля")
            return

        def operation() -> tuple[
            str,
            list[MarketOrder],
            list[MarketOrder],
            dict[int, LocationInfo],
            dict[int, int],
            dict[int, float],
            int,
            str,
            OrderQuote,
            OrderQuote,
        ]:
            item_name, type_id = find_item(entered_name, load_items(ITEMS_FILE))
            official_system = ""
            origin_system_id = None
            if entered_system:
                official_system, origin_system_id = find_solar_system(entered_system)
            access_token = self.sso.get_access_token()
            (
                sell_orders,
                buy_orders,
                locations,
                jump_counts,
                security_statuses,
                previous_day_volume,
                sell_quote,
                buy_quote,
            ) = get_item_orders(
                type_id,
                access_token=access_token,
                origin_system_id=origin_system_id,
                quantity=quantity,
            )
            return (
                item_name,
                sell_orders,
                buy_orders,
                locations,
                jump_counts,
                security_statuses,
                previous_day_volume,
                official_system,
                sell_quote,
                buy_quote,
            )

        self._run_in_background(
            operation,
            self._show_single_item,
            f"Загрузка цен: {entered_name}...",
        )

    def _show_single_item(
        self,
        result: tuple[
            str,
            list[MarketOrder],
            list[MarketOrder],
            dict[int, LocationInfo],
            dict[int, int],
            dict[int, float],
            int,
            str,
            OrderQuote,
            OrderQuote,
        ],
    ) -> None:
        """Отобразить подробный результат одиночного поиска."""
        (
            item_name,
            sell_orders,
            buy_orders,
            locations,
            jump_counts,
            security_statuses,
            previous_day_volume,
            official_system,
            sell_quote,
            buy_quote,
        ) = result
        if official_system:
            self.origin_system.set(official_system)
        self._clear_table()
        for order in sell_orders:
            self._insert_order(
                item_name,
                "Sell",
                order,
                locations,
                jump_counts,
                security_statuses,
                previous_day_volume,
            )
        for order in buy_orders:
            self._insert_order(
                item_name,
                "Buy",
                order,
                locations,
                jump_counts,
                security_statuses,
                previous_day_volume,
            )
        self.quote_summary.set(
            self._format_quote_summary(sell_quote, buy_quote)
        )

    @staticmethod
    def _format_quote(quote: OrderQuote) -> str:
        """Сформировать короткое описание стоимости одной стороны сделки."""
        if quote.filled_volume == 0:
            return f"нет подходящих ордеров (не хватает {quote.missing_volume:,})"
        text = (
            f"{quote.filled_volume:,}/{quote.requested_volume:,} ед.; "
            f"средняя {quote.average_price:,.2f} ISK; "
            f"сумма {quote.total_price:,.2f} ISK"
        )
        if quote.missing_volume:
            text += f"; не хватает {quote.missing_volume:,}"
        return text

    def _format_quote_summary(
        self,
        sell_quote: OrderQuote,
        buy_quote: OrderQuote,
    ) -> str:
        """Собрать понятную сводку покупки и продажи партии."""
        return (
            f"Купить по Sell: {self._format_quote(sell_quote)}\n"
            f"Продать в Buy: {self._format_quote(buy_quote)}\n"
            "Buy выбираются только по выгодности цены, без ограничения дальности."
        )

    def add_item(self) -> None:
        """Найти официальный type_id и сохранить предмет в items.json."""
        entered_name = self.item_name.get().strip()
        if not entered_name:
            self._show_error("Введите точное английское название предмета")
            return

        def operation() -> tuple[str, int]:
            # Пустой словарь принуждает find_item проверить название через ESI.
            item_name, type_id = find_item(entered_name, {})
            save_item(ITEMS_FILE, item_name, type_id)
            return item_name, type_id

        self._run_in_background(
            operation,
            self._item_added,
            f"Получение type_id для {entered_name}...",
        )

    def _item_added(self, result: tuple[str, int]) -> None:
        """Сообщить об успешном добавлении предмета."""
        item_name, type_id = result
        self.item_name.set(item_name)
        messagebox.showinfo(
            "Предмет добавлен",
            f"{item_name} добавлен в items.json\ntype_id: {type_id}",
        )

    def view_my_items(self) -> None:
        """Показать лучший Sell и Buy для всех предметов из items.json."""
        entered_system = self.origin_system.get().strip()

        def operation() -> tuple[list[tuple[
            str,
            list[MarketOrder],
            list[MarketOrder],
            dict[int, LocationInfo],
            dict[int, int],
            dict[int, float],
            int,
            OrderQuote,
            OrderQuote,
        ]], str]:
            results = []
            official_system = ""
            origin_system_id = None
            if entered_system:
                official_system, origin_system_id = find_solar_system(entered_system)
            access_token = self.sso.get_access_token()
            for item_name, type_id in load_items(ITEMS_FILE).items():
                (
                    sell_orders,
                    buy_orders,
                    locations,
                    jump_counts,
                    security_statuses,
                    previous_day_volume,
                    sell_quote,
                    buy_quote,
                ) = get_item_orders(
                    type_id,
                    limit=1,
                    access_token=access_token,
                    origin_system_id=origin_system_id,
                )
                results.append(
                    (
                        item_name,
                        sell_orders,
                        buy_orders,
                        locations,
                        jump_counts,
                        security_statuses,
                        previous_day_volume,
                        sell_quote,
                        buy_quote,
                    )
                )
            return results, official_system

        self._run_in_background(
            operation,
            self._show_my_items,
            "Загрузка всех предметов из items.json...",
        )

    def _show_my_items(
        self,
        result: tuple[list[
            tuple[
                str,
                list[MarketOrder],
                list[MarketOrder],
                dict[int, LocationInfo],
                dict[int, int],
                dict[int, float],
                int,
                OrderQuote,
                OrderQuote,
            ]
        ], str],
    ) -> None:
        """Заполнить таблицу сводкой пользовательского списка."""
        results, official_system = result
        if official_system:
            self.origin_system.set(official_system)
        self._clear_table()
        for (
            item_name,
            sell_orders,
            buy_orders,
            locations,
            jump_counts,
            security_statuses,
            previous_day_volume,
            _sell_quote,
            _buy_quote,
        ) in results:
            for order in sell_orders:
                self._insert_order(
                    item_name,
                    "Sell",
                    order,
                    locations,
                    jump_counts,
                    security_statuses,
                    previous_day_volume,
                )
            for order in buy_orders:
                self._insert_order(
                    item_name,
                    "Buy",
                    order,
                    locations,
                    jump_counts,
                    security_statuses,
                    previous_day_volume,
                )

    def _update_sso_status(self) -> None:
        """Обновить текст и доступность кнопок авторизации."""
        if self.sso.has_session:
            character = self.sso.character_name or "сохранённый персонаж"
            self.sso_status.set(f"EVE SSO: {character}")
            self.logout_button.configure(state="normal")
        else:
            self.sso_status.set("EVE SSO: вход не выполнен")
            self.logout_button.configure(state="disabled")

    def login_sso(self) -> None:
        """Настроить Client ID при необходимости и запустить браузерный вход."""
        if not self.sso.is_configured:
            client_id = simpledialog.askstring(
                "Настройка EVE SSO",
                "Вставьте Client ID приложения с developers.eveonline.com.\n\n"
                f"Callback URL приложения должен быть:\n{DEFAULT_REDIRECT_URI}",
                parent=self.root,
            )
            if client_id is None:
                return
            try:
                self.sso.configure(client_id)
            except RuntimeError as error:
                self._show_error(str(error))
                return

        self._run_in_background(
            self.sso.login,
            self._login_completed,
            "Ожидание входа в браузере EVE Online...",
        )

    def _login_completed(self, character_name: str) -> None:
        """Обновить интерфейс после успешного входа персонажа."""
        self._update_sso_status()
        messagebox.showinfo(
            "EVE SSO",
            f"Вход выполнен: {character_name}\n\n"
            "Повторите поиск цен, чтобы получить доступные названия структур.",
        )

    def logout_sso(self) -> None:
        """Удалить локальную OAuth-сессию персонажа."""
        try:
            self.sso.logout()
        except RuntimeError as error:
            self._show_error(str(error))
            return
        self._update_sso_status()


def main() -> None:
    """Создать и запустить главное графическое окно приложения."""
    root = tk.Tk()
    MarketAnalyzerApp(root)
    root.mainloop()
