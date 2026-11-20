from unittest import TestCase

from ai.evaluation import matches_expected


class EvaluationTests(TestCase):
    def test_item_order_and_note_case_do_not_change_meaning(self):
        actual = {
            "items": [
                {"dish_id": "one", "quantity": "1", "note": None},
                {"dish_id": "one", "quantity": "1", "note": "sem sal"},
            ]
        }
        expected = {
            "items": [
                {"dish_id": "one", "quantity": "1", "note": "Sem sal"},
                {"dish_id": "one", "quantity": "1", "note": None},
            ]
        }
        self.assertTrue(matches_expected(actual, expected))

    def test_misattributed_note_is_rejected(self):
        self.assertFalse(
            matches_expected(
                {"items": [{"dish_id": "two", "quantity": "1", "note": "sem sal"}]},
                {"items": [{"dish_id": "one", "quantity": "1", "note": "sem sal"}]},
            )
        )
