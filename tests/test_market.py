"""Модульные тесты отбора локаций и расчёта расстояний."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from eve_market_analyzer import market  # noqa: E402


class MarketLocationTests(unittest.TestCase):
    def test_hidden_structure_is_replaced_by_next_available_order(self) -> None:
        orders = [
            {"price": 10.0, "is_buy_order": False, "location_id": 10**12},
            {"price": 11.0, "is_buy_order": False, "location_id": 60000001},
            {"price": 12.0, "is_buy_order": False, "location_id": 60000002},
        ]
        station_info = {
            60000001: ("Station A", 30000142),
            60000002: ("Station B", 30000144),
        }

        with patch.object(
            market,
            "get_location_info",
            side_effect=lambda location_id, _token: (
                (market.UNKNOWN_LOCATION, None)
                if location_id >= market.STRUCTURE_ID_MIN
                else station_info[location_id]
            ),
        ):
            selected, locations = market.select_available_orders(
                orders,
                is_buy_order=False,
                limit=2,
                access_token=None,
            )

        self.assertEqual([order["price"] for order in selected], [11.0, 12.0])
        self.assertEqual(set(locations), {60000001, 60000002})

    def test_buy_orders_keep_descending_price_after_filtering(self) -> None:
        orders = [
            {"price": 8.0, "is_buy_order": True, "location_id": 1},
            {"price": 10.0, "is_buy_order": True, "location_id": 2},
            {"price": 9.0, "is_buy_order": True, "location_id": 3},
        ]

        with patch.object(
            market,
            "get_location_info",
            return_value=("Station", 30000142),
        ):
            selected, _ = market.select_available_orders(
                orders,
                is_buy_order=True,
                limit=2,
                access_token=None,
            )

        self.assertEqual([order["price"] for order in selected], [10.0, 9.0])

    def test_jump_counts_are_mapped_to_locations(self) -> None:
        locations = {
            60000001: ("Station A", 30000142),
            60000002: ("Station B", 30000144),
        }

        with patch.object(
            market,
            "get_jump_count",
            side_effect=lambda origin, destination: destination - origin,
        ):
            jumps = market.get_jump_counts(30000140, locations)

        self.assertEqual(jumps, {60000001: 2, 60000002: 4})

    def test_same_system_requires_zero_jumps(self) -> None:
        self.assertEqual(market.get_jump_count(30000142, 30000142), 0)


if __name__ == "__main__":
    unittest.main()