import logging
from datetime import timedelta

from celery import shared_task
from django.db.models import F, Q
from django.utils import timezone

from orders.models import OrderDraft, TicketCloseDraft
from telegram.models import TelegramUpdate

logger = logging.getLogger(__name__)


@shared_task(
    acks_late=True, reject_on_worker_lost=True, soft_time_limit=270, time_limit=300
)
def process_telegram_update_task(update_pk: int) -> None:
    from telegram.processing import process_telegram_update

    process_telegram_update(update_pk)


@shared_task(soft_time_limit=45, time_limit=60)
def deliver_draft_result(draft_id: int) -> None:
    from telegram.processing import deliver_result

    deliver_result(draft_id)


@shared_task(soft_time_limit=45, time_limit=60)
def deliver_close_result(draft_id: int) -> None:
    from telegram.processing import deliver_close_result as deliver

    deliver(draft_id)


def enqueue_update(update_pk: int, countdown: int = 0) -> None:
    try:
        if countdown:
            process_telegram_update_task.apply_async(
                args=[update_pk], countdown=countdown
            )
        else:
            process_telegram_update_task.delay(update_pk)
    except Exception as exc:
        logger.warning("Telegram enqueue %s failed (%s)", update_pk, type(exc).__name__)


def enqueue_delivery(draft_id: int) -> None:
    try:
        deliver_draft_result.delay(draft_id)
    except Exception as exc:
        logger.warning(
            "Telegram result enqueue %s failed (%s)", draft_id, type(exc).__name__
        )


def enqueue_close_delivery(draft_id: int) -> None:
    try:
        deliver_close_result.delay(draft_id)
    except Exception as exc:
        logger.warning("Telegram close enqueue %s failed (%s)", draft_id, type(exc).__name__)


@shared_task
def recover_pending_updates() -> None:
    now = timezone.now()
    TicketCloseDraft.objects.filter(
        status="settling", settling_since__lte=now - timedelta(minutes=5)
    ).update(status="needs_review", failure_code="fiscal_uncertain")
    for pk in (
        TelegramUpdate.objects.filter(
            Q(status="pending") | Q(status="processing", lease_until__lte=now)
        )
        .values_list("pk", flat=True)
        .iterator()
    ):
        enqueue_update(pk)
    for pk in (
        OrderDraft.objects.exclude(status="processing")
        .filter(
            ~Q(delivered_status=F("status"))
            | Q(status="awaiting_confirmation", expires_at__lte=now)
        )
        .filter(Q(delivery_lease_until__isnull=True) | Q(delivery_lease_until__lte=now))
        .values_list("pk", flat=True)
        .iterator()
    ):
        enqueue_delivery(pk)

    for pk in (
        TicketCloseDraft.objects.exclude(status__in=["processing", "settling"])
        .filter(
            ~Q(delivered_status=F("status"))
            | Q(status="awaiting_confirmation", expires_at__lte=now)
        )
        .filter(Q(delivery_lease_until__isnull=True) | Q(delivery_lease_until__lte=now))
        .values_list("pk", flat=True)
        .iterator()
    ):
        enqueue_close_delivery(pk)

    # The recovery command also works when publishing the original on_commit failed.
    from orders.models import OrderDispatch
    from orders.services import dispatch_order_effects

    for order_id in (
        OrderDispatch.objects.filter(
            Q(notification_enqueued=False)
            | Q(kitchen_enqueued=False)
            | Q(bar_enqueued=False)
        )
        .values_list("order_id", flat=True)
        .iterator()
    ):
        dispatch_order_effects(order_id)
