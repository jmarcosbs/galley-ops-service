"""Shared ticket settlement path for app and Telegram."""

import logging
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from rest_framework.exceptions import ValidationError

from orders.helpers import OrderHelper
from orders.models import (
    DishOrder,
    Ticket,
    TicketSettlement,
    TicketSettlementItem,
    TicketStatus,
)
from orders.services import broadcast_open_tables
from orders.tasks import print_settlement_task
from orders.types import SerializedSettlementItemDataType

logger = logging.getLogger(__name__)


class SettlementUnavailable(ValidationError):
    """The table cannot be settled; no fiscal request has been sent."""


def settle_ticket(
    *,
    ticket: Ticket,
    actor,
    items: list[dict] | None = None,
    additions_percentage: Decimal = Decimal("10"),
    discounts_percentage: Decimal = Decimal("0"),
) -> TicketSettlement:
    with transaction.atomic():

        # Recarrega e tranca o ticket para evitar fechamentos concorrentes.
        ticket = (
            Ticket.objects.select_for_update()
            .filter(
                pk=ticket.pk,
                status__in=[TicketStatus.OPEN, TicketStatus.PARTIALLY_CLOSED],
            )
            .first()
        )
        if not ticket:
            raise SettlementUnavailable("Ticket não encontrado ou já fechado.")

        ticket_dish_orders = DishOrder.objects.select_for_update().filter(
            order__ticket=ticket
        )
        locked_dish_order_ids = list(ticket_dish_orders.values_list("id", flat=True))
        ticket_dish_orders = (
            DishOrder.objects.filter(id__in=locked_dish_order_ids)
            .select_related(
                "order__ticket", "dish", "dish__category", "custom_dish"
            )
            .prefetch_related("settlement_items")
        )
        dish_orders_by_uuid = {
            dish_order.uuid: dish_order for dish_order in ticket_dish_orders
        }
        if items is None:
            items = [
                {
                    "dish_order_uuid": dish_order.uuid,
                    "dish_order_quantity": dish_order.quantity,
                }
                for dish_order in ticket_dish_orders
                if dish_order.quantity > 0
            ]
        if not items:
            raise SettlementUnavailable("A conta não possui itens pendentes.")

        half_dish_uuids: set[UUID] = set()
        entry_dish_uuids: set[UUID] = set()
        for dish_order in ticket_dish_orders:
            dish = dish_order.dish
            category_name = (
                dish.category.name
                if dish and getattr(dish, "category", None)
                else None
            )
            is_entry = bool(category_name and "entrada" in category_name.casefold())
            if is_entry:
                entry_dish_uuids.add(dish_order.uuid)

            settled_total = sum(
                Decimal(str(settlement_item.quantity))
                for settlement_item in dish_order.settlement_items.all()
            )
            original_quantity = Decimal(str(dish_order.quantity)) + settled_total
            if original_quantity == Decimal("0.5") and not is_entry:
                half_dish_uuids.add(dish_order.uuid)
        has_half_pair = len(half_dish_uuids) >= 2

        items_with_orders: list[
            tuple[SerializedSettlementItemDataType, DishOrder, bool]
        ] = []
        for item in items:
            dish_order = dish_orders_by_uuid.get(item["dish_order_uuid"])
            if dish_order is None:
                raise ValidationError("Este item não pertence ao ticket informado.")

            if Decimal(str(item["dish_order_quantity"])) > Decimal(
                str(dish_order.quantity)
            ):
                raise ValidationError(
                    "A quantidade informada é maior que o saldo do item do pedido."
                )

            apply_half_increase = (
                has_half_pair
                and dish_order.uuid in half_dish_uuids
                and dish_order.uuid not in entry_dish_uuids
            )
            items_with_orders.append((item, dish_order, apply_half_increase))

        prepared_items: list[
            tuple[SerializedSettlementItemDataType, DishOrder, Decimal, bool]
        ] = []
        full_value = Decimal("0")
        for item, dish_order, apply_half_increase in items_with_orders:
            dish = dish_order.dish_or_custom_dish
            dish_price = Decimal(str(dish.price))
            quantity = Decimal(str(item["dish_order_quantity"]))
            multiplier = Decimal("1.3") if apply_half_increase else Decimal("1")
            line_total = dish_price * quantity * multiplier
            charged_unit_price = dish_price * multiplier

            full_value += line_total
            prepared_items.append(
                (item, dish_order, charged_unit_price, apply_half_increase)
            )

        final_value = (
            full_value
            * (1 + Decimal(additions_percentage) / 100)
            * (1 - Decimal(discounts_percentage) / 100)
        )

        settlement = TicketSettlement.objects.create(
            ticket=ticket,
            settled_by=actor,
            additions_value=full_value * Decimal(additions_percentage) / 100,
            discounts_value=full_value * Decimal(discounts_percentage) / 100,
            full_value=full_value,
            final_value=final_value,
        )

        for item, dish_order, unit_price, apply_half_increase in prepared_items:
            TicketSettlementItem.objects.create(
                settlement=settlement,
                dish_order=dish_order,
                dish_order_price=unit_price,
                quantity=item["dish_order_quantity"],
                charged_half_portion=apply_half_increase,
            )

        has_remaining_items = DishOrder.objects.filter(
            order__ticket=ticket, quantity__gt=0
        ).exists()
        if settlement.is_partial != has_remaining_items:
            settlement.is_partial = has_remaining_items
            settlement.save(update_fields=["is_partial", "updated_at"])

        helper = OrderHelper()
        try:
            response = helper.send_nfce(settlement)
        except ValidationError:
            raise
        except Exception:
            logger.exception(
                "Erro ao emitir NFC-e para fechamento %s", settlement.id
            )
            raise
        if not response or not response.get("success"):
            logger.error(
                "Falha na emissão da NFC-e para fechamento %s, abortando fechamento.",
                settlement.id,
            )
            raise ValidationError(
                "Falha na emissão da NFC-e; conta não foi fechada."
            )

        settlement_id_for_print = settlement.id
        transaction.on_commit(
            lambda sid=settlement_id_for_print: print_settlement_task.delay(sid)
        )

    broadcast_open_tables()
    return settlement

