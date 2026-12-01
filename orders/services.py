from __future__ import annotations

import logging
from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth.models import User
from django.db import connection, transaction
from rest_framework.exceptions import ValidationError

from menu.models import CustomDish, Dish, SideDish
from nfce.models import NCM
from orders.consumers import OpenTablesConsumer
from orders.helpers import OrderHelper
from orders.models import (
    DishOrder,
    DishOrderSideDish,
    Order,
    Ticket,
    TicketSettlement,
    TicketStatus,
)
from orders.selectors import serialize_open_tables, serialize_settlement_history
from orders.types import SerializedOrderDataType

logger = logging.getLogger(__name__)


def broadcast_open_tables() -> None:
    """
    Envia atualização das mesas abertas/parciais para o grupo de websocket.
    Ignora silenciosamente se não houver camada de canais configurada.
    """

    channel_layer = get_channel_layer()
    if not channel_layer:
        return

    async_to_sync(channel_layer.group_send)(
        OpenTablesConsumer.group_name,
        {
            "type": "open_tables_updated",
            "tables": serialize_open_tables(include_items=True),
            "history": serialize_settlement_history(),
        },
    )


def cancel_ticket_settlement(settlement: TicketSettlement, justification: str) -> None:
    justification = (justification or "").strip()
    if len(justification) < 15:
        raise ValueError("A justificativa deve ter pelo menos 15 caracteres.")
    if settlement.canceled:
        raise ValueError("Este fechamento já está cancelado.")
    required_fields = (
        "nfce_access_key",
        "nfce_authorization_protocol",
        "nfce_emitter_cnpj",
        "nfce_emitter_uf",
    )
    missing_fields = [
        field for field in required_fields if not getattr(settlement, field)
    ]
    if missing_fields:
        raise ValueError("Dados fiscais ausentes para cancelamento.")

    helper = OrderHelper()
    with transaction.atomic():
        try:
            response = helper.cancel_nfce(settlement, justification)
        except ValueError as exc:
            raise ValueError(str(exc))

        raw_response = None
        status_code = ""
        message = ""
        success = False
        if isinstance(response, dict):
            raw_response = response.get("raw_response")
            status_code = response.get("status_code") or ""
            message = response.get("message") or ""
            success = response.get("success", False)
        else:
            raw_response = response

        readable_response = None
        if raw_response:
            if isinstance(raw_response, (bytes, bytearray)):
                readable_response = raw_response.decode("utf-8", errors="ignore")
            else:
                readable_response = str(raw_response)

        if not success:
            logger.error(
                (
                    "Falha ao cancelar NFC-e para fechamento %s: status=%s msg=%s "
                    "payload=%s"
                ),
                settlement.id,
                status_code,
                message,
                readable_response,
            )
            raise ValueError(
                message or "Falha ao cancelar NFC-e; fechamento não foi cancelado."
            )

        cancelation_xml = None
        if readable_response:
            cancelation_xml = readable_response

        for item in settlement.items.select_related("dish_order"):
            dish_order = item.dish_order
            dish_order.quantity += item.quantity
            dish_order.save(update_fields=["quantity", "updated_at"])

        settlement.canceled = True
        settlement.cancelation_xml = cancelation_xml
        settlement.save(update_fields=["canceled", "cancelation_xml", "updated_at"])
        settlement.ticket.refresh_status_from_orders()
        transaction.on_commit(lambda: broadcast_open_tables())


# The API and voice confirmation share this transactional boundary.


def lock_table(number: int, is_outside: bool) -> None:
    """Serialize opening/adding for a table, including when no ticket exists yet."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"galley-table:{number}:{int(is_outside)}"],
        )


def _create_dish_order_from_payload(
    order: Order, dish_data: dict[str, Any]
) -> DishOrder:
    """
    Cria um DishOrder (e relacionamentos) a partir de dados validados do serializer.
    """
    if dish_data.get("dish_uuid"):
        dish = Dish.objects.get(uuid=dish_data["dish_uuid"])
        dish_order = DishOrder.objects.create(
            order=order,
            dish=dish,
            quantity=dish_data["amount"],
            note=dish_data.get("dish_note"),
        )

        for side_dish_data in dish_data.get("side_dishes", []):
            side_dish = SideDish.objects.get(uuid=side_dish_data["side_dish_uuid"])
            option = dish.side_dish_options.filter(side_dishes=side_dish).first()
            if not option:
                raise ValidationError(
                    f"Acompanhamento {side_dish} não disponível para {dish}."
                )
            DishOrderSideDish.objects.create(
                dish_order=dish_order, option=option, side_dish=side_dish
            )
    else:
        custom_data = dish_data["custom_dish"]
        ncm = NCM.objects.get(code=custom_data["ncm"])

        custom_dish = CustomDish.objects.create(
            name=custom_data["name"],
            price=custom_data["price"],
            ncm=ncm,
            department=custom_data["department"],
        )

        dish_order = DishOrder.objects.create(
            order=order,
            custom_dish=custom_dish,
            quantity=dish_data["amount"],
            note=dish_data.get("dish_note"),
        )

    return dish_order


@transaction.atomic
def create_order(*, actor: User, payload: SerializedOrderDataType) -> Order:
    from orders.models import OrderDispatch

    number, outside = payload["ticket"], payload.get("is_outside", False)
    lock_table(number, outside)
    ticket = (
        Ticket.objects.select_for_update()
        .filter(
            number=number,
            is_outside=outside,
            status__in=[TicketStatus.OPEN, TicketStatus.PARTIALLY_CLOSED],
        )
        .first()
    )
    if ticket is None:
        ticket = Ticket.objects.create(
            number=number,
            is_outside=outside,
            created_by=actor,
            status=TicketStatus.OPEN,
        )
    order = Order.objects.create(
        ticket=ticket, waiter=actor, note=payload.get("general_note")
    )
    for item in payload["dishes"]:
        _create_dish_order_from_payload(order, item)
    OrderDispatch.objects.create(order=order)
    transaction.on_commit(lambda: dispatch_order_effects(order.pk), robust=True)
    transaction.on_commit(broadcast_open_tables, robust=True)
    return order


@transaction.atomic
def dispatch_order_effects(order_id: int) -> None:
    """Retry publishing each effect independently; never create an Order here.

    A broker acknowledgement followed by a DB failure can cause redelivery.
    This is recoverable publication, not exactly-once physical printing.
    """
    from orders.models import OrderDispatch
    from orders.tasks import (
        print_bar_order_task,
        print_kitchen_order_task,
        send_order_notification_task,
    )

    dispatch = OrderDispatch.objects.select_for_update().get(order_id=order_id)
    for field, task in (
        ("notification_enqueued", send_order_notification_task),
        ("kitchen_enqueued", print_kitchen_order_task),
        ("bar_enqueued", print_bar_order_task),
    ):
        if getattr(dispatch, field):
            continue
        try:
            task.delay(order_id)
        except Exception as exc:
            logger.warning(
                "Order %s dispatch %s failed (%s)", order_id, field, type(exc).__name__
            )
        else:
            setattr(dispatch, field, True)
            dispatch.save(update_fields=[field, "updated_at"])
