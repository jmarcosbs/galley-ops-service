from unittest import TestCase
from unittest.mock import patch

from ai.close_parser import parse_close_request
from ai.order_parser import parse_order
from ai.schemas import MenuSnapshot
from ai.table_area import resolve_table_area


class TableAreaTests(TestCase):
    def test_internal_by_default(self):
        for text in ["Mesa 2, um suco", "Um suco na mesa dois", "mesa interna 2"]:
            with self.subTest(text=text):
                self.assertIs(resolve_table_area(text), False)

    def test_explicit_external_markers(self):
        for text in ["mesa R2", "mesa R 2", "mesa erre dois",
                     "mesa externa 2", "mesa 2 externa", "mesa de fora 2"]:
            with self.subTest(text=text):
                self.assertIs(resolve_table_area(text), True)

    def test_beverage_negation_does_not_change_area(self):
        self.assertIs(resolve_table_area(
            "Suco sem açúcar e sem gelo na mesa R2"), True)
        self.assertIs(resolve_table_area(
            "Suco sem açúcar e sem gelo na mesa 2"), False)

    def test_negated_or_conflicting_area_requires_clarification(self):
        for text in ["não é mesa R2", "não é mesa externa 2",
                     "mesa interna 2 ou mesa externa 2", "mesa 2 não é externa"]:
            with self.subTest(text=text):
                self.assertIsNone(resolve_table_area(text))

    @patch("ai.order_parser.build_order_model")
    def test_order_model_cannot_invent_external_area(self, factory):
        factory.return_value.with_structured_output.return_value.invoke.return_value = {
            "status": "ready", "table_number": 2, "is_outside": True,
            "items": [{"dish_id": "00000000-0000-0000-0000-000000000001",
                       "quantity": 1}],
        }
        result = parse_order("Um suco na mesa 2", MenuSnapshot(dishes=[]))
        self.assertEqual(result.table_number, 2)
        self.assertIs(result.is_outside, False)

    @patch("ai.order_parser.build_order_model")
    def test_explicit_external_area_is_preserved(self, factory):
        factory.return_value.with_structured_output.return_value.invoke.return_value = {
            "status": "ready", "table_number": 2, "is_outside": False,
            "items": [{"dish_id": "00000000-0000-0000-0000-000000000001",
                       "quantity": 1}],
        }
        result = parse_order("Um suco na mesa R2", MenuSnapshot(dishes=[]))
        self.assertIs(result.is_outside, True)

    @patch("ai.order_parser.build_order_model")
    def test_conflicting_area_returns_no_executable_order(self, factory):
        factory.return_value.with_structured_output.return_value.invoke.return_value = {
            "status": "ready", "table_number": 2, "is_outside": True,
            "items": [{"dish_id": "00000000-0000-0000-0000-000000000001",
                       "quantity": 1}],
        }
        result = parse_order("Mesa interna 2 ou mesa externa 2", MenuSnapshot(dishes=[]))
        self.assertEqual(result.status, "needs_retry")
        self.assertIsNone(result.table_number)
        self.assertEqual(result.items, [])

    @patch("ai.close_parser.build_order_model")
    def test_close_model_cannot_invent_external_area(self, factory):
        factory.return_value.with_structured_output.return_value.invoke.return_value = {
            "status": "ready", "table_number": 2, "is_outside": True,
        }
        result = parse_close_request("Fechar a conta da mesa 2")
        self.assertEqual(result.table_number, 2)
        self.assertIs(result.is_outside, False)

    @patch("ai.close_parser.build_order_model")
    def test_close_conflicting_area_is_rejected(self, factory):
        factory.return_value.with_structured_output.return_value.invoke.return_value = {
            "status": "ready", "table_number": 2, "is_outside": True,
        }
        result = parse_close_request("Fechar a mesa interna 2 ou mesa externa 2")
        self.assertEqual(result.status, "needs_retry")
        self.assertIsNone(result.table_number)
