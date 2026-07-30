"""Получение рыночных ордеров EVE Online через ESI API."""

import json
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests

from .paths import ITEMS_FILE

REGION_ID = 10000002  # The Forge — регион, в котором находится Jita.
REGION_NAME = "The Forge"
ORDERS_TO_SHOW = 5
REQUEST_TIMEOUT = 10
ESI_BASE_URL = "https://esi.evetech.net/latest"
UNKNOWN_LOCATION = "Название локации недоступно"
PRIVATE_STRUCTURE = "Структура недоступна выбранному персонажу"
STRUCTURE_ID_MIN = 1_000_000_000_000

# Один ордер ESI представлен словарём с ключами вроде price и volume_remain.
MarketOrder = dict[str, Any]
LocationInfo = tuple[str, int | None]


@dataclass(frozen=True)
class OrderQuote:
    """Итог исполнения заданного количества по нескольким ордерам."""

    requested_volume: int
    filled_volume: int
    total_price: float

    @property
    def average_price(self) -> float:
        """Вернуть среднюю цену фактически исполненной части партии."""
        if self.filled_volume == 0:
            return 0.0
        return self.total_price / self.filled_volume

    @property
    def missing_volume(self) -> int:
        """Вернуть объём, которого не хватает в подходящих ордерах."""
        return self.requested_volume - self.filled_volume


def load_items(file_path: Path) -> dict[str, int]:
    """Загрузить локальный справочник названий и type_id из JSON-файла."""
    if not file_path.exists():
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text("{}\n", encoding="utf-8")
        except OSError as error:
            raise RuntimeError(
                f"Не удалось создать личный список {file_path.name}: {error}"
            ) from error

    try:
        with file_path.open(encoding="utf-8") as file:
            items = json.load(file)
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Не удалось прочитать {file_path.name}: {error}") from error

    if not isinstance(items, dict):
        raise RuntimeError(f"Файл {file_path.name} должен содержать JSON-объект")

    try:
        return {str(name): int(type_id) for name, type_id in items.items()}
    except (TypeError, ValueError) as error:
        raise RuntimeError(
            f"Файл {file_path.name} содержит некорректный type_id"
        ) from error


def save_item(file_path: Path, item_name: str, type_id: int) -> None:
    """Добавить предмет в JSON-справочник, сохранив остальные записи."""
    items = load_items(file_path)

    # Удаляем вариант с другим регистром, чтобы не создавать дубликаты.
    duplicate_name = next(
        (
            known_name
            for known_name in items
            if known_name.casefold() == item_name.casefold()
        ),
        None,
    )
    if duplicate_name is not None:
        del items[duplicate_name]

    items[item_name] = type_id
    sorted_items = dict(sorted(items.items(), key=lambda item: item[0].casefold()))

    try:
        with file_path.open("w", encoding="utf-8") as file:
            json.dump(sorted_items, file, ensure_ascii=False, indent=4)
            file.write("\n")
    except OSError as error:
        raise RuntimeError(f"Не удалось сохранить {file_path.name}: {error}") from error


def find_item(item_name: str, local_items: dict[str, int]) -> tuple[str, int]:
    """Найти предмет сначала локально, а затем через официальный поиск ESI."""
    normalized_name = item_name.strip().casefold()
    for known_name, type_id in local_items.items():
        if known_name.casefold() == normalized_name:
            return known_name, type_id

    # POST /universe/ids преобразует точные названия сущностей EVE в ID.
    # В отличие от устаревшего /search этот публичный маршрут не требует входа.
    url = f"{ESI_BASE_URL}/universe/ids/"
    params = {"language": "en"}

    try:
        response = requests.post(
            url,
            params=params,
            json=[item_name.strip()],
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()
        found_items = data.get("inventory_types", [])
        if not isinstance(found_items, list):
            raise ValueError("ESI вернул результат поиска неожиданного формата")
    except (requests.RequestException, ValueError) as error:
        raise RuntimeError(f"Не удалось выполнить поиск предмета: {error}") from error

    if not found_items:
        raise RuntimeError(
            "Предмет не найден. Введите точное английское название, "
            "например Hemorphite."
        )

    found_item = found_items[0]
    try:
        official_name = str(found_item["name"])
        type_id = int(found_item["id"])
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("ESI вернул неполные данные предмета") from error

    return official_name, type_id


def find_solar_system(system_name: str) -> tuple[str, int]:
    """Преобразовать точное название солнечной системы в официальный ID."""
    url = f"{ESI_BASE_URL}/universe/ids/"
    try:
        response = requests.post(
            url,
            params={"language": "en"},
            json=[system_name.strip()],
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        systems = response.json().get("systems", [])
        if not isinstance(systems, list):
            raise ValueError("ESI вернул результат поиска неожиданного формата")
    except (requests.RequestException, ValueError) as error:
        raise RuntimeError(f"Не удалось найти солнечную систему: {error}") from error

    if not systems:
        raise RuntimeError(
            "Солнечная система не найдена. Введите точное английское название, "
            "например Jita."
        )

    try:
        return str(systems[0]["name"]), int(systems[0]["id"])
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("ESI вернул неполные данные солнечной системы") from error


@lru_cache(maxsize=256)
def get_system_region_id(system_id: int) -> int:
    """Получить ID региона, в котором находится солнечная система."""
    try:
        system_response = requests.get(
            f"{ESI_BASE_URL}/universe/systems/{system_id}/",
            timeout=REQUEST_TIMEOUT,
        )
        system_response.raise_for_status()
        constellation_id = int(system_response.json()["constellation_id"])

        constellation_response = requests.get(
            f"{ESI_BASE_URL}/universe/constellations/{constellation_id}/",
            timeout=REQUEST_TIMEOUT,
        )
        constellation_response.raise_for_status()
        return int(constellation_response.json()["region_id"])
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        raise RuntimeError(f"Не удалось определить регион системы: {error}") from error


def get_market_orders(region_id: int, type_id: int) -> list[MarketOrder]:
    """Получить все страницы ордеров указанного предмета в регионе.

    ESI возвращает не более одной страницы за запрос. Количество доступных
    страниц находится в HTTP-заголовке ``X-Pages``.

    Args:
        region_id: Идентификатор региона EVE Online.
        type_id: Идентификатор типа предмета EVE Online.

    Returns:
        Список рыночных ордеров со всех доступных страниц.

    Raises:
        RuntimeError: Если ESI недоступен или вернул некорректные данные.
    """
    url = f"{ESI_BASE_URL}/markets/{region_id}/orders/"
    params: dict[str, int | str] = {
        "datasource": "tranquility",
        "order_type": "all",
        "type_id": type_id,
        "page": 1,
    }
    orders: list[MarketOrder] = []

    try:
        with requests.Session() as session:
            # Первый ответ сообщает, сколько всего страниц нужно загрузить.
            response = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            first_page = response.json()

            if not isinstance(first_page, list):
                raise ValueError("ESI вернул JSON неожиданного формата")

            orders.extend(first_page)
            page_count = int(response.headers.get("X-Pages", "1"))

            for page in range(2, page_count + 1):
                params["page"] = page
                response = session.get(
                    url,
                    params=params,
                    timeout=REQUEST_TIMEOUT,
                )
                response.raise_for_status()
                page_orders = response.json()

                if not isinstance(page_orders, list):
                    raise ValueError("ESI вернул JSON неожиданного формата")

                orders.extend(page_orders)
    except (requests.RequestException, ValueError) as error:
        raise RuntimeError(f"Не удалось получить ордера из ESI: {error}") from error

    return orders


@lru_cache(maxsize=256)
def get_station_info(location_id: int) -> LocationInfo:
    """Получить название и систему NPC-станции рыночного ордера.

    Публичный ESI не раскрывает большинство названий цитаделей без ESI
    Authentication, поэтому для недоступной локации возвращается пояснение.
    """
    url = f"{ESI_BASE_URL}/universe/stations/{location_id}/"

    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        name = data.get("name")
        system_id = data.get("system_id")
        if isinstance(name, str) and isinstance(system_id, int):
            return name, system_id
    except (requests.RequestException, ValueError):
        pass

    return UNKNOWN_LOCATION, None


def get_structure_info(location_id: int, access_token: str) -> LocationInfo:
    """Получить имя и систему Upwell-структуры с авторизацией EVE SSO."""
    url = f"{ESI_BASE_URL}/universe/structures/{location_id}/"
    try:
        response = requests.get(
            url,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()
        name = data.get("name")
        system_id = data.get("solar_system_id")
        if isinstance(name, str) and isinstance(system_id, int):
            return name, system_id
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code in {403, 404}:
            return PRIVATE_STRUCTURE, None
    except (requests.RequestException, ValueError):
        pass
    return UNKNOWN_LOCATION, None


def get_location_info(
    location_id: int,
    access_token: str | None = None,
) -> LocationInfo:
    """Получить доступные пользователю название и систему одной локации."""
    # ID Upwell-структур лежат в отдельном диапазоне. Без SSO не отправляем
    # заведомо бесполезный запрос станции и сразу скрываем такой ордер.
    if location_id >= STRUCTURE_ID_MIN:
        if not access_token:
            return UNKNOWN_LOCATION, None
        return get_structure_info(location_id, access_token)
    return get_station_info(location_id)


def get_location_info_map(
    orders: list[MarketOrder],
    access_token: str | None = None,
) -> dict[int, LocationInfo]:
    """Создать справочник location_id → название и система локации."""
    location_ids = {
        int(order["location_id"])
        for order in orders
        if "location_id" in order
    }
    location_info = {}
    for location_id in location_ids:
        location_info[location_id] = get_location_info(location_id, access_token)
    return location_info


@lru_cache(maxsize=512)
def get_jump_count(origin_system_id: int, destination_system_id: int) -> int:
    """Получить число прыжков по безопасному маршруту ESI."""
    if origin_system_id == destination_system_id:
        return 0

    url = (
        f"{ESI_BASE_URL}/route/{origin_system_id}/{destination_system_id}/"
    )
    try:
        response = requests.get(
            url,
            params={"flag": "shortest"},
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        route = response.json()
        if not isinstance(route, list) or not route:
            raise ValueError("ESI вернул маршрут неожиданного формата")
        return len(route) - 1
    except (requests.RequestException, ValueError) as error:
        raise RuntimeError(f"Не удалось рассчитать маршрут: {error}") from error


def get_jump_counts(
    origin_system_id: int | None,
    location_info: dict[int, LocationInfo],
) -> dict[int, int]:
    """Рассчитать прыжки до каждой доступной системы выбранных ордеров."""
    if origin_system_id is None:
        return {}
    return {
        location_id: get_jump_count(origin_system_id, system_id)
        for location_id, (_, system_id) in location_info.items()
        if system_id is not None
    }


def get_best_orders(
    orders: list[MarketOrder],
    *,
    is_buy_order: bool,
    limit: int,
) -> list[MarketOrder]:
    """Отфильтровать покупки/продажи и выбрать лучшие по цене ордера."""
    matching_orders = [
        order
        for order in orders
        if order.get("is_buy_order") is is_buy_order
    ]

    # Для покупки выгоднее самая высокая цена, для продажи — самая низкая.
    return sorted(
        matching_orders,
        key=lambda order: float(order.get("price", 0)),
        reverse=is_buy_order,
    )[:limit]


def is_buy_order_in_range(
    order: MarketOrder,
    *,
    origin_system_id: int,
    origin_region_id: int,
    order_system_id: int,
    jump_count: int,
) -> bool:
    """Проверить, принимает ли Buy-ордер товар из выбранной системы.

    Диапазон ``station`` нельзя подтвердить только по названию системы:
    персонаж должен находиться именно на станции ордера. Поэтому такой ордер
    консервативно исключается из списка доступных «из текущей системы».
    """
    order_range = str(order.get("range", "station")).casefold()
    if order_range == "region":
        return origin_region_id == REGION_ID
    if order_range == "solarsystem":
        return origin_system_id == order_system_id
    if order_range == "station":
        return False

    try:
        allowed_jumps = int(order_range)
    except ValueError:
        return False
    return origin_region_id == REGION_ID and jump_count <= allowed_jumps


def calculate_order_quote(
    orders: list[MarketOrder],
    quantity: int,
) -> OrderQuote:
    """Рассчитать сумму и среднюю цену партии по отсортированному стакану.

    Ордер пропускается, если оставшаяся часть запрошенной партии меньше его
    ``min_volume``. Это предотвращает расчёт сделки, которую нельзя исполнить.
    """
    if quantity <= 0:
        raise ValueError("Количество должно быть больше нуля")

    remaining = quantity
    total_price = 0.0
    filled_volume = 0

    for order in orders:
        if remaining == 0:
            break
        available = max(0, int(order.get("volume_remain", 0)))
        minimum = max(1, int(order.get("min_volume", 1)))
        taken = min(remaining, available)
        if taken < minimum:
            continue
        filled_volume += taken
        remaining -= taken
        total_price += taken * float(order.get("price", 0))

    return OrderQuote(quantity, filled_volume, total_price)


def select_available_orders(
    orders: list[MarketOrder],
    *,
    is_buy_order: bool,
    limit: int,
    access_token: str | None,
    origin_system_id: int | None = None,
    origin_region_id: int | None = None,
    quote_quantity: int | None = None,
) -> tuple[list[MarketOrder], dict[int, LocationInfo]]:
    """Выбрать лучшие видимые и доступные по range ордера."""
    sorted_orders = get_best_orders(
        orders,
        is_buy_order=is_buy_order,
        limit=len(orders),
    )
    selected: list[MarketOrder] = []
    locations: dict[int, LocationInfo] = {}

    for order in sorted_orders:
        location_id = int(order.get("location_id", 0))
        if location_id not in locations:
            locations[location_id] = get_location_info(location_id, access_token)
        name, _ = locations[location_id]
        if name in {UNKNOWN_LOCATION, PRIVATE_STRUCTURE}:
            continue
        order_system_id = locations[location_id][1]
        if (
            is_buy_order
            and origin_system_id is not None
            and origin_region_id is not None
            and order_system_id is not None
        ):
            jumps = get_jump_count(origin_system_id, order_system_id)
            if not is_buy_order_in_range(
                order,
                origin_system_id=origin_system_id,
                origin_region_id=origin_region_id,
                order_system_id=order_system_id,
                jump_count=jumps,
            ):
                continue
        selected.append(order)
        enough_for_table = len(selected) >= limit
        enough_for_quote = (
            quote_quantity is None
            or calculate_order_quote(selected, quote_quantity).missing_volume == 0
        )
        if enough_for_table and enough_for_quote:
            break

    selected_ids = {int(order.get("location_id", 0)) for order in selected}
    return selected, {
        location_id: info
        for location_id, info in locations.items()
        if location_id in selected_ids
    }


def get_item_orders(
    type_id: int,
    *,
    limit: int = ORDERS_TO_SHOW,
    access_token: str | None = None,
    origin_system_id: int | None = None,
    quantity: int = 1,
) -> tuple[
    list[MarketOrder],
    list[MarketOrder],
    dict[int, LocationInfo],
    dict[int, int],
    OrderQuote,
    OrderQuote,
]:
    """Получить ордера, расстояния и цены заданной партии."""
    orders = get_market_orders(REGION_ID, type_id)
    origin_region_id = (
        get_system_region_id(origin_system_id)
        if origin_system_id is not None
        else None
    )
    sell_candidates, sell_locations = select_available_orders(
        orders,
        is_buy_order=False,
        limit=limit,
        access_token=access_token,
        quote_quantity=quantity,
    )
    buy_candidates, buy_locations = select_available_orders(
        orders,
        is_buy_order=True,
        limit=limit,
        access_token=access_token,
        origin_system_id=origin_system_id,
        origin_region_id=origin_region_id,
        quote_quantity=quantity,
    )
    location_info = sell_locations | buy_locations
    jump_counts = get_jump_counts(origin_system_id, location_info)
    return (
        sell_candidates[:limit],
        buy_candidates[:limit],
        location_info,
        jump_counts,
        calculate_order_quote(sell_candidates, quantity),
        calculate_order_quote(buy_candidates, quantity),
    )


def print_orders(
    title: str,
    orders: list[MarketOrder],
    location_info: dict[int, LocationInfo],
) -> None:
    """Вывести ордера компактной таблицей без служебных полей ESI."""
    print(f"\n{title}")
    print(
        f"{'№':>2}  {'Цена, ISK':>16}  {'Доступно':>12}  "
        f"{'Мин. объём':>12}  Станция"
    )
    print("─" * 95)

    if not orders:
        print("Ордера не найдены")
        return

    for number, order in enumerate(orders, start=1):
        price = float(order.get("price", 0))
        volume = int(order.get("volume_remain", 0))
        min_volume = int(order.get("min_volume", 1))
        location_id = int(order.get("location_id", 0))
        station_name = location_info.get(
            location_id,
            (UNKNOWN_LOCATION, None),
        )[0]
        print(
            f"{number:>2}  "
            f"{price:>16,.2f}  "
            f"{volume:>12,}  "
            f"{min_volume:>12,}  "
            f"{station_name}"
        )


def main() -> None:
    """Загрузить и вывести лучшие ордера на покупку и продажу."""
    # Windows часто использует cp1251, которая не поддерживает символы таблицы.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    try:
        local_items = load_items(ITEMS_FILE)
        try:
            entered_name = input("Введите английское название предмета: ")
        except EOFError:
            print("Ошибка: используйте app.py для запуска графического окна")
            return
        if not entered_name.strip():
            print("Ошибка: название предмета не может быть пустым")
            return

        item_name, type_id = find_item(entered_name, local_items)
    except RuntimeError as error:
        print(f"Ошибка: {error}")
        return

    try:
        sell_orders, buy_orders, location_info, _, _, _ = get_item_orders(type_id)
    except RuntimeError as error:
        print(f"Ошибка: {error}")
        return

    print(f"\nРынок: {item_name} — {REGION_NAME}")
    print_orders("Лучшие предложения на продажу", sell_orders, location_info)
    print_orders("Лучшие заявки на покупку", buy_orders, location_info)
