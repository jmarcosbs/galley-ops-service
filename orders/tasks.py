from __future__ import annotations

import logging
from typing import Literal
from celery import shared_task

from orders.models import Order, TicketSettlement
from printer.service import PrintService
from telegram.service import TelegramService

logger = logging.getLogger(__name__)


def _refresh_order(order_id: int) -> Order | None:
    try:
        return (
            Order.objects.select_related("ticket", "waiter")
            .prefetch_related("dish_orders__dish", "dish_orders__custom_dish")
            .get(id=order_id)
        )
    except Order.DoesNotExist:
        logger.warning("Order %s não encontrado para processamento do task.", order_id)
        return None


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
    queue="notifications",
)
def send_order_notification_task(self, order_id: int) -> None:
    order = _refresh_order(order_id)
    if not order:
        return

    TelegramService().send_order_notification(order)


def _print_order_for_department(
    order_id: int, department: Literal["kitchen", "bar"]
) -> dict[str, object]:
    order = _refresh_order(order_id)
    if not order:
        return {"success": False, "reason": "order-not-found"}

    success, status_code, response_text = PrintService().print_order(order, department)
    if not success:
        logger.warning(
            "Celery: falha na impressão de %s para pedido %s (status=%s, response=%s)",
            department,
            order_id,
            status_code,
            response_text,
        )
    return {"success": success, "status": status_code, "response": response_text}


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
    queue="kitchen",
)
def print_kitchen_order_task(self, order_id: int) -> dict[str, object]:
    return _print_order_for_department(order_id, "kitchen")


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
    queue="bar",
)
def print_bar_order_task(self, order_id: int) -> dict[str, object]:
    return _print_order_for_department(order_id, "bar")


@shared_task(
    bind=True,
    queue="printing",
)
def print_order_task(self, order_id: int) -> dict[str, object]:
    """Process orders already queued before kitchen/bar were separated."""
    results = []
    for department in ("kitchen", "bar"):
        try:
            results.append(_print_order_for_department(order_id, department))
        except Exception:
            logger.exception("Legacy printing failed for %s on order %s", department, order_id)
            results.append({"success": False})
    return {"success": all(result["success"] for result in results)}


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
    queue="printing",
)
def print_settlement_task(self, settlement_id: int) -> dict[str, object]:
    try:
        settlement = TicketSettlement.objects.select_related("ticket", "settled_by").get(
            id=settlement_id
        )
    except TicketSettlement.DoesNotExist:
        logger.warning(
            "Settlement %s não encontrado ao tentar imprimir conta.", settlement_id
        )
        return {"success": False, "reason": "settlement-not-found"}

    printer_service = PrintService()
    success, status_code, response_text = printer_service.print_bill(settlement)
    if not success:
        logger.warning(
            "Celery: falha impressoras para fechamento %s (status=%s, response=%s)",
            settlement_id,
            status_code,
            response_text,
        )
    return {"success": success, "status": status_code, "response": response_text}
