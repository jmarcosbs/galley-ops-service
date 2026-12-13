from unittest import TestCase
from unittest.mock import patch

from pydantic import ValidationError

from ai.order_parser import parse_order
from ai.schemas import MenuSnapshot, ParseResult

DISH = "00000000-0000-0000-0000-000000000001"


def ready(**changes):
    data = dict(
        status="ready",
        table_number=12,
        is_outside=False,
        items=[dict(dish_id=DISH, quantity="2", note=None, side_dish_ids=[])],
        general_note=None,
        reason=None,
    )
    return data | changes


class ParserTests(TestCase):
    def test_ready_schema_rejects_empty_items(self):
        with self.assertRaises(ValidationError):
            ParseResult(**ready(items=[]))

    def test_ready_schema_rejects_missing_table(self):
        with self.assertRaises(ValidationError):
            ParseResult(**ready(table_number=None))

    def test_quantity_rejects_nonfinite_or_nonpositive(self):
        for quantity in ["0", "-1", "NaN", "Infinity"]:
            with self.subTest(quantity=quantity), self.assertRaises(ValidationError):
                ParseResult(**ready(items=[dict(dish_id=DISH, quantity=quantity)]))

    @patch("ai.order_parser.build_order_model")
    def test_parser_returns_typed_result(self, factory):
        factory.return_value.with_structured_output.return_value.invoke.return_value = (
            ready()
        )
        result = parse_order("Mesa 12, duas batatas", MenuSnapshot(dishes=[]))
        self.assertEqual(result.table_number, 12)
        self.assertEqual(str(result.items[0].quantity), "2")
        self.assertIsInstance(result, ParseResult)

    def test_retry_contains_no_executable_order(self):
        with self.assertRaises(ValidationError):
            ParseResult(**ready(status="needs_retry", reason="ambiguous_item"))

    def test_rejected_null_items_are_normalized_without_order_data(self):
        result = ParseResult(status="needs_retry", reason="unclear", items=None)
        self.assertEqual(result.items, [])
        self.assertIsNone(result.table_number)

    def test_ready_null_items_remain_invalid(self):
        with self.assertRaises(ValidationError):
            ParseResult(**ready(items=None))

    def test_rejected_null_items_cannot_include_a_table(self):
        with self.assertRaises(ValidationError):
            ParseResult(status="needs_retry", reason="unclear", items=None,
                        table_number=1, is_outside=False)
