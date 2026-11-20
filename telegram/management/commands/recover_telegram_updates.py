from django.core.management.base import BaseCommand

from telegram.tasks import recover_pending_updates


class Command(BaseCommand):
    help = "Requeue pending updates, expired leases and undelivered results."

    def handle(self, *args, **options):
        recover_pending_updates()
        self.stdout.write("Telegram recovery scan completed")
