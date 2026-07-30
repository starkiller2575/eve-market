"""Модульные тесты отбора ордеров, расстояний и стоимости партии."""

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


class BuyOrderRangeTests(unittest.TestCase):
    def test_region_order_is_available_inside_the_forge(self) -> None:
        self.assertTrue(
            market.is_buy_order_in_range(
                {"range": "region"},
                origin_system_id=30000144,
                origin_region_id=market.REGION_ID,
                order_system_id=30000142,
                jump_count=1,
            )
        )

    def test_solar_system_order_is_only_available_in_same_system(self) -> None:
        self.assertTrue(
            market.is_buy_order_in_range(
                {"range": "solarsystem"},
                origin_system_id=30000142,
                origin_region_id=market.REGION_ID,
                order_system_id=30000142,
                jump_count=0,
            )
        )
        self.assertFalse(
            market.is_buy_order_in_range(
                {"range": "solarsystem"},
                origin_system_id=30000144,
                origin_region_id=market.REGION_ID,
                order_system_id=30000142,
                jump_count=1,
            )
        )

    def test_numeric_range_uses_jump_count(self) -> None:
        order = {"range": "5"}
        common = {
            "origin_system_id": 30000144,
            "origin_region_id": market.REGION_ID,
            "order_system_id": 30000142,
        }
        self.assertTrue(market.is_buy_order_in_range(order, jump_count=5, **common))
        self.assertFalse(market.is_buy_order_in_range(order, jump_count=6, **common))

    def test_station_order_is_conservatively_hidden(self) -> None:
        self.assertFalse(
            market.is_buy_order_in_range(
                {"range": "station"},
                origin_system_id=30000142,
                origin_region_id=market.REGION_ID,
                order_system_id=30000142,
                jump_count=0,
            )
        )

    def test_selection_replaces_buy_order_outside_range(self) -> None:
        orders = [
            {
                "price": 10.0,
                "is_buy_order": True,
                "location_id": 1,
                "range": "1",
            },
            {
                "price": 9.0,
                "is_buy_order": True,
                "location_id": 2,
                "range": "5",
            },
        ]
        systems = {1: ("Too far", 30000150), 2: ("Available", 30000145)}

        with (
            patch.object(
                market,
                "get_location_info",
                side_effect=lambda location_id, _token: systems[location_id],
            ),
            patch.object(
                market,
                "get_jump_count",
                side_effect=lambda _origin, destination: {
                    30000150: 6,
                    30000145: 3,
                }[destination],
            ),
        ):
            selected, _ = market.select_available_orders(
                orders,
                is_buy_order=True,
                limit=1,
                access_token=None,
                origin_system_id=30000142,
                origin_region_id=market.REGION_ID,
            )

        self.assertEqual([order["price"] for order in selected], [9.0])


class OrderQuoteTests(unittest.TestCase):
    def test_quote_uses_multiple_price_levels(self) -> None:
        orders = [
            {"price": 10.0, "volume_remain": 3, "min_volume": 1},
            {"price": 12.0, "volume_remain": 10, "min_volume": 1},
        ]

        quote = market.calculate_order_quote(orders, 5)

        self.assertEqual(quote.filled_volume, 5)
        self.assertEqual(quote.missing_volume, 0)
        self.assertEqual(quote.total_price, 54.0)
        self.assertEqual(quote.average_price, 10.8)

    def test_quote_reports_missing_volume(self) -> None:
        quote = market.calculate_order_quote(
            [{"price": 10.0, "volume_remain": 3, "min_volume": 1}],
            5,
        )

        self.assertEqual(quote.filled_volume, 3)
        self.assertEqual(quote.missing_volume, 2)

    def test_quote_skips_order_when_minimum_cannot_be_met(self) -> None:
        orders = [
            {"price": 10.0, "volume_remain": 10, "min_volume": 6},
            {"price": 12.0, "volume_remain": 5, "min_volume": 1},
        ]

        quote = market.calculate_order_quote(orders, 5)

        self.assertEqual(quote.filled_volume, 5)
        self.assertEqual(quote.total_price, 60.0)

    def test_quote_rejects_non_positive_quantity(self) -> None:
        with self.assertRaises(ValueError):
            market.calculate_order_quote([], 0)


if __name__ == "__main__":
    unittest.main()
