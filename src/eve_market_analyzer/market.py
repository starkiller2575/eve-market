"""Получение рыночных ордеров EVE Online через ESI API."""

import json
import sys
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

# Один ордер ESI представлен словарём с ключами вроде price и volume_remain.
MarketOrder = dict[str, Any]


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
def get_station_name(location_id: int) -> str:
    """Получить название NPC-станции по location_id рыночного ордера.

    Публичный ESI не раскрывает большинство названий цитаделей без ESI
    Authentication, поэтому для недоступной локации возвращается пояснение.
    """
    url = f"{ESI_BASE_URL}/universe/stations/{location_id}/"

    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        name = data.get("name")
        if isinstance(name, str):
            return name
    except (requests.RequestException, ValueError):
        pass

    return UNKNOWN_LOCATION


def get_structure_name(location_id: int, access_token: str) -> str:
    """Получить имя Upwell-структуры с авторизацией EVE SSO."""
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
        if isinstance(name, str):
            return name
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code in {403, 404}:
            return PRIVATE_STRUCTURE
    except (requests.RequestException, ValueError):
        pass
    return UNKNOWN_LOCATION


def get_location_names(
    orders: list[MarketOrder],
    access_token: str | None = None,
) -> dict[int, str]:
    """Создать справочник location_id → название для выбранных ордеров."""
    location_ids = {
        int(order["location_id"])
        for order in orders
        if "location_id" in order
    }
    location_names = {}
    for location_id in location_ids:
        name = get_station_name(location_id)
        if name == UNKNOWN_LOCATION and access_token:
            name = get_structure_name(location_id, access_token)
        location_names[location_id] = name
    return location_names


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


def get_item_orders(
    type_id: int,
    *,
    limit: int = ORDERS_TO_SHOW,
    access_token: str | None = None,
) -> tuple[list[MarketOrder], list[MarketOrder], dict[int, str]]:
    """Получить лучшие Sell/Buy и названия их локаций для интерфейса."""
    orders = get_market_orders(REGION_ID, type_id)
    sell_orders = get_best_orders(orders, is_buy_order=False, limit=limit)
    buy_orders = get_best_orders(orders, is_buy_order=True, limit=limit)
    location_names = get_location_names(
        sell_orders + buy_orders,
        access_token=access_token,
    )
    return sell_orders, buy_orders, location_names


def print_orders(
    title: str,
    orders: list[MarketOrder],
    location_names: dict[int, str],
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
        station_name = location_names.get(location_id, UNKNOWN_LOCATION)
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
        sell_orders, buy_orders, location_names = get_item_orders(type_id)
    except RuntimeError as error:
        print(f"Ошибка: {error}")
        return

    print(f"\nРынок: {item_name} — {REGION_NAME}")
    print_orders("Лучшие предложения на продажу", sell_orders, location_names)
    print_orders("Лучшие заявки на покупку", buy_orders, location_names)



