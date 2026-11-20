from django.test import TestCase
from django.utils import timezone

from orders.drafts import prepare_draft
from orders.tests.fixtures import dish, waiter
from orders.tests.test_draft_preparation import draft_for, interpretation
from telegram.templates import SummaryTooLong, render_draft


class TemplateTests(TestCase):
    def setUp(self):
        self.user, self.item = waiter(), dish()
        self.draft = prepare_draft(
            draft_id=draft_for(self.user).pk,
            result=interpretation(self.item),
            now=timezone.now(),
        )

    def test_summary_escapes_notes(self):
        self.draft.parsed_payload["dishes"][0]["dish_note"] = "<b>Sem sal & açúcar</b>"
        text, _ = render_draft(self.draft)
        self.assertIn("&lt;b&gt;Sem sal &amp; açúcar&lt;/b&gt;", text)

    def test_summary_contains_every_item(self):
        self.draft.parsed_payload["dishes"].append(
            self.draft.parsed_payload["dishes"][0]
        )
        text, _ = render_draft(self.draft)
        self.assertEqual(text.count("Batata frita"), 2)
        self.assertIn("12", text)

    def test_callback_data_fits_telegram_limit(self):
        _, markup = render_draft(self.draft)
        for row in markup["inline_keyboard"]:
            for button in row:
                self.assertLessEqual(len(button["callback_data"].encode()), 64)

    def test_long_summary_never_truncates_items(self):
        self.draft.parsed_payload["general_note"] = "x" * 4100
        with self.assertRaises(SummaryTooLong):
            render_draft(self.draft)
