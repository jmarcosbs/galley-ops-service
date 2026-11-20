from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from orders.models import OrderDraft, TicketCloseDraft
from telegram.models import TelegramUpdate


class Command(BaseCommand):
    help = "Remove terminal voice content after 7 days; keep IDs for deduplication."

    @transaction.atomic
    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(days=7)
        active = ["processing", "awaiting_confirmation"]
        drafts = OrderDraft.objects.exclude(status__in=active).filter(
            updated_at__lt=cutoff
        )
        count = drafts.update(transcript="", parsed_payload={})
        count += TicketCloseDraft.objects.exclude(
            status__in=active + ["settling"]
        ).filter(updated_at__lt=cutoff).update(transcript="")
        TelegramUpdate.objects.filter(
            status__in=["done", "failed"], updated_at__lt=cutoff
        ).exclude(draft__status__in=active).exclude(
            close_draft__status__in=active + ["settling"]
        ).update(payload={})
        self.stdout.write(
            f"Purged content of {count} terminal drafts; identifiers preserved"
        )
