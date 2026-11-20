from django.conf import settings
from django.db import models

from common.models import CommonTimedModel


class TelegramAccount(CommonTimedModel):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="telegram_account",
    )
    telegram_user_id = models.BigIntegerField(unique=True)
    active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.user} ({self.telegram_user_id})"


class TelegramUpdate(CommonTimedModel):
    bot_key = models.CharField(max_length=64)
    update_id = models.BigIntegerField()
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default="pending")
    attempts = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=100, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["bot_key", "update_id"], name="unique_telegram_bot_update"
            )
        ]
        indexes = [models.Index(fields=["status", "lease_until"])]
