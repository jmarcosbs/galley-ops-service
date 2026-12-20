from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any, cast

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from nfce.models import NCM
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from idempotency_key.decorators import idempotency_key
from menu.models import Dish, SideDish, CustomDish
from orders.settlements import settle_ticket
from orders.selectors import serialize_open_tables
from orders.serializers import (
    OrderSerializer,
    TicketItemAddSerializer,
    TicketItemIncreaseSerializer,
    TicketItemRemoveSerializer,
    TicketSettlementSerializer,
    TicketSettlementCancelSerializer,
    TicketUpdateSerializer,
)
from orders.models import (
    DishOrder,
    DishOrderSideDish,
    Order,
    Ticket,
    TicketSettlement,
)
from orders.services import (broadcast_open_tables, cancel_ticket_settlement,
                             create_order, _create_dish_order_from_payload)
from orders.types import (
    SerializedOrderDataType,
    SerializedSettlementDataType,
)
from orders.tasks import (
    print_order_task,
    send_order_notification_task,
)
from printer.service import PrintService
import logging

logger = logging.getLogger(__name__)




@method_decorator(idempotency_key(), name="dispatch")
class OrderView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request: Request):
        user = request.user

        serializer = OrderSerializer(data=request.data)
        if not serializer.is_valid():
            logger.warning(
                "Order payload inválido: %s | data=%s", serializer.errors, request.data
            )
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        serialized_order_data: SerializedOrderDataType = cast(
            SerializedOrderDataType, serializer.validated_data
        )

        try:
            create_order(actor=user, payload=serialized_order_data)

        except ValidationError as exc:
            return Response(
                {"detail": exc.detail if hasattr(exc, "detail") else str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Dish.DoesNotExist:
            return Response(
                {"detail": "Prato não encontrado."}, status=status.HTTP_400_BAD_REQUEST
            )
        except SideDish.DoesNotExist:
            return Response(
                {"detail": "Acompanhamento não encontrado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(status=status.HTTP_200_OK)


@method_decorator(idempotency_key(), name="dispatch")
class TicketItemAddView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request: Request):
        serializer = TicketItemAddSerializer(data=request.data)
        if not serializer.is_valid():
            logger.warning(
                "Payload inválido ao adicionar item: %s | data=%s",
                serializer.errors,
                request.data,
            )
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        ticket = cast(Ticket, serializer.context.get("ticket"))
        if not ticket:
            raise ValidationError("Ticket não encontrado ou já fechado.")

        dish_data = dict(serializer.validated_data)
        dish_data.pop("ticket_number", None)
        dish_data.pop("is_outside", None)

        dish_order: DishOrder | None = None
        try:
            with cast(AbstractContextManager, transaction.atomic()):
                order = Order.objects.create(
                    ticket=ticket,
                    waiter=request.user,
                    note=None,
                )
                dish_order = _create_dish_order_from_payload(order, dish_data)

        except ValidationError as exc:
            return Response(
                {"detail": exc.detail if hasattr(exc, "detail") else str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Dish.DoesNotExist:
            return Response(
                {"detail": "Prato não encontrado."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except SideDish.DoesNotExist:
            return Response(
                {"detail": "Acompanhamento não encontrado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        broadcast_open_tables()

        return Response(
            {
                "detail": "Item adicionado com sucesso.",
                "item_uuid": str(dish_order.uuid) if dish_order else None,
            },
            status=status.HTTP_201_CREATED,
        )


@method_decorator(idempotency_key(), name="dispatch")
class TicketItemRemoveView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request: Request):
        serializer = TicketItemRemoveSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        ticket = cast(Ticket, serializer.context.get("ticket"))
        dish_order = cast(DishOrder, serializer.context.get("dish_order"))
        quantity = serializer.validated_data["quantity"]

        with cast(AbstractContextManager, transaction.atomic()):
            dish_order.quantity -= quantity
            dish_order.save(update_fields=["quantity", "updated_at"])
            ticket.refresh_status_from_orders()
            transaction.on_commit(lambda: broadcast_open_tables())

        return Response(
            {
                "detail": "Item removido com sucesso.",
                "remaining_quantity": dish_order.quantity,
            },
            status=status.HTTP_200_OK,
        )


@method_decorator(idempotency_key(), name="dispatch")
class TicketItemIncreaseView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request: Request):
        serializer = TicketItemIncreaseSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        ticket = cast(Ticket, serializer.context.get("ticket"))
        dish_order = cast(DishOrder, serializer.context.get("dish_order"))
        quantity = serializer.validated_data["quantity"]

        with cast(AbstractContextManager, transaction.atomic()):
            dish_order.quantity += quantity
            dish_order.save(update_fields=["quantity", "updated_at"])
            ticket.refresh_status_from_orders()
            transaction.on_commit(lambda: broadcast_open_tables())

        return Response(
            {
                "detail": "Quantidade atualizada com sucesso.",
                "current_quantity": dish_order.quantity,
            },
            status=status.HTTP_200_OK,
        )


@method_decorator(idempotency_key(), name="dispatch")
class TicketSettlementView(APIView):
    """
    Cria um fechamento (total ou parcial) para um ticket.
    Espera payload:
    {
        "ticket_number": int,
        "total_before_additions_and_discounts": decimal,
        "additions": decimal,
        "total_amount": decimal,
        "items": [
            {"dish_order_uuid": UUID, "quantity": float},
            ...
        ]
    }
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request):
        serializer = TicketSettlementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data: SerializedSettlementDataType = cast(
            SerializedSettlementDataType, serializer.validated_data
        )

        ticket = cast(Ticket, serializer.context.get("ticket"))
        if not ticket:
            raise ValidationError("Ticket não encontrado ou já fechado.")

        settle_ticket(
            ticket=ticket, actor=request.user, items=data["items"],
            additions_percentage=data["additions_percentage"],
            discounts_percentage=data.get("discounts_percentage") or Decimal("0"),
        )

        return Response(status=status.HTTP_201_CREATED)


class TicketSettlementReprintView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request: Request, settlement_uuid: str):
        settlement = get_object_or_404(
            TicketSettlement.objects.select_related("ticket", "settled_by"),
            uuid=settlement_uuid,
        )

        printer_service = PrintService()
        try:
            from uuid import uuid4
            success, printer_status, printer_response = printer_service.print_bill(
                settlement, reprint_id=uuid4()
            )
        except Exception as exc:  # pragma: no cover
            logger.exception(
                "Erro ao reimprimir fechamento %s na impressora de contas: %s",
                settlement.id,
                exc,
            )
            raise ValidationError("Erro ao reimprimir cupom.")

        if not success:
            logger.error(
                "Falha ao reimprimir fechamento %s (status=%s, response=%s)",
                settlement.id,
                printer_status,
                printer_response,
            )
            raise ValidationError(
                "Não foi possível reimprimir o cupom. Tente novamente em instantes."
            )

        return Response(status=status.HTTP_204_NO_CONTENT)


class TicketUpdateView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request: Request):
        serializer = TicketUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        ticket = cast(Ticket, serializer.validated_data["ticket"])
        new_number = serializer.validated_data["number"]
        new_is_outside = serializer.validated_data["is_outside"]

        updates: dict[str, Any] = {}
        if ticket.number != new_number:
            updates["number"] = new_number
        if ticket.is_outside != new_is_outside:
            updates["is_outside"] = new_is_outside

        if updates:
            for field, value in updates.items():
                setattr(ticket, field, value)
            ticket.save(update_fields=[*updates.keys(), "updated_at"])
            broadcast_open_tables()

        return Response(
            {
                "detail": (
                    "Mesa atualizada com sucesso."
                    if updates
                    else "Nenhuma alteração aplicada."
                ),
                "updated": bool(updates),
                "ticket": {
                    "uuid": str(ticket.uuid),
                    "number": ticket.number,
                    "label": ticket.table_label,
                    "is_outside": ticket.is_outside,
                },
            },
            status=status.HTTP_200_OK,
        )


class OpenTablesView(APIView):
    """Retorna mesas abertas/parciais com itens e totais."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request):
        tables = serialize_open_tables(include_items=True)
        return Response({"tables": tables}, status=status.HTTP_200_OK)


@method_decorator(idempotency_key(), name="dispatch")
class TicketSettlementCancelView(APIView):
    """
    Cancela um fechamento.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request):
        if not request.user.is_superuser:
            raise ValidationError("Apenas superusuários podem cancelar fechamentos.")

        serializer = TicketSettlementCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        settlement = cast(TicketSettlement, serializer.context.get("settlement"))
        justification = cast(str, serializer.validated_data["justification"])

        try:
            cancel_ticket_settlement(settlement, justification)
        except ValueError as exc:
            raise ValidationError(str(exc))

        return Response(status=status.HTTP_204_NO_CONTENT)
