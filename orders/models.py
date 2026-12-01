from django.conf import settings
from typing import Any, cast

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from decimal import Decimal
from common.models import CommonTimedModel, CommonUUIDModel
from menu.models import Dish, SideDish, SideDishOption, CustomDish


class Order(CommonTimedModel, CommonUUIDModel):
    ticket = models.ForeignKey(
        "orders.Ticket",
        on_delete=models.CASCADE,
        related_name="orders",
    )
    waiter = models.ForeignKey(User, on_delete=models.CASCADE)
    note = models.TextField(blank=True, null=True)
    dishes = models.ManyToManyField(
        Dish,
        through="DishOrder",
        related_name="orders",
        blank=True,
    )


class DishOrder(CommonTimedModel, CommonUUIDModel):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="dish_orders",
    )
    dish = models.ForeignKey(
        Dish,
        on_delete=models.CASCADE,
        related_name="dish_orders",
        null=True,
        blank=True,
    )
    custom_dish = models.ForeignKey(
        CustomDish,
        on_delete=models.CASCADE,
        related_name="dish_orders",
        null=True,
        blank=True,
    )
    quantity = models.FloatField()
    note = models.TextField(blank=True, null=True)

    @property
    def dish_or_custom_dish(self) -> Dish | CustomDish:
        return cast(Dish | CustomDish, self.dish or self.custom_dish)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(dish__isnull=False, custom_dish__isnull=True)
                    | models.Q(dish__isnull=True, custom_dish__isnull=False)
                ),
                name="dishorder_requires_one_item",
            )
        ]


class DishOrderSideDish(CommonUUIDModel, CommonTimedModel):
    dish_order = models.ForeignKey(
        DishOrder, on_delete=models.CASCADE, related_name="side_dish_selections"
    )
    option = models.ForeignKey(SideDishOption, on_delete=models.PROTECT)
    side_dish = models.ForeignKey(SideDish, on_delete=models.CASCADE)

    class Meta:
        unique_together = ("dish_order", "side_dish")


class TicketStatus(models.TextChoices):
    OPEN = "open", "Aberta"
    CLOSED = "closed", "Fechada"
    PARTIALLY_CLOSED = "partially_paid", "Parcialmente fechada"
    CANCELLED = "cancelled", "Cancelada"


class Ticket(CommonUUIDModel, CommonTimedModel):
    number = models.IntegerField()
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    status = models.CharField(max_length=255, choices=TicketStatus.choices)
    is_outside = models.BooleanField(default=False)

    def __str__(self):
        return f"Ticket #{self.number} ({self.status})"

    @property
    def table_label(self) -> str:
        prefix = "R" if self.is_outside else ""
        return f"{prefix}{self.number}"

    def refresh_status_from_orders(self):
        """
        Atualiza o status com base nos itens pendentes nos pedidos ligados ao ticket.
        - Se não houver itens pendentes, fecha.
        - Se houver liquidação e ainda restarem itens, marca como parcialmente fechado.
        """
        has_orders = self.orders.exists()
        has_pending_items = DishOrder.objects.filter(
            order__in=self.orders.all(), quantity__gt=0
        ).exists()
        has_active_settlements = self.settlements.filter(canceled=False).exists()

        if not has_orders or not has_pending_items:
            new_status = TicketStatus.CLOSED
        elif has_active_settlements:
            new_status = TicketStatus.PARTIALLY_CLOSED
        else:
            new_status = TicketStatus.OPEN

        if self.status != new_status:
            self.status = new_status
            super().save(update_fields=["status", "updated_at"])

    # Adiciona constraint que um pedido só pode estar em um ticket
    # Adiciona constraint que um ticket só pode ter um pedido aberto
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["number", "is_outside"],
                condition=Q(status__in=[TicketStatus.OPEN, TicketStatus.PARTIALLY_CLOSED]),
                name="unique_open_ticket_number",
            ),
        ]


class TicketSettlement(CommonUUIDModel, CommonTimedModel):
    ticket = models.ForeignKey(
        Ticket, on_delete=models.CASCADE, related_name="settlements"
    )
    settled_by = models.ForeignKey(User, on_delete=models.PROTECT)
    # Total antes dos acrescimos e descontos
    full_value = models.DecimalField(max_digits=10, decimal_places=2)
    additions_value = models.DecimalField(max_digits=10, decimal_places=2)
    discounts_value = models.DecimalField(max_digits=10, decimal_places=2)
    final_value = models.DecimalField(max_digits=10, decimal_places=2)
    nfce_xml = models.TextField(blank=True, null=True)
    nfce_qrcode_url = models.URLField(blank=True, null=True)
    nfce_access_key = models.CharField(max_length=44, blank=True, null=True)
    nfce_access_key_url = models.URLField(blank=True, null=True)
    nfce_number = models.CharField(max_length=9, blank=True, null=True)
    nfce_series = models.CharField(max_length=5, blank=True, null=True)
    nfce_emission_datetime = models.DateTimeField(blank=True, null=True)
    nfce_authorization_protocol = models.CharField(max_length=64, blank=True, null=True)
    nfce_authorization_datetime = models.DateTimeField(blank=True, null=True)
    nfce_emitter_cnpj = models.CharField(max_length=20, blank=True, null=True)
    nfce_emitter_uf = models.CharField(max_length=2, blank=True, null=True)

    nfce_last_consult_payload = models.TextField(blank=True, null=True)
    nfce_last_status_code = models.CharField(max_length=10, blank=True, null=True)
    nfce_last_status_message = models.CharField(max_length=255, blank=True, null=True)

    canceled = models.BooleanField(default=False)
    cancelation_xml = models.TextField(blank=True, null=True)
    is_partial = models.BooleanField(default=False)

    @property
    def total_taxes(self):
        return sum(item.total_taxes for item in self.items.all())

    @property
    def nfce_issued_at(self):
        """Backward-compatible alias for emission datetime."""
        return self.nfce_emission_datetime

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Após salvar o settlement, garante que o ticket seja reavaliado
        self.ticket.refresh_status_from_orders()


class TicketSettlementItem(CommonUUIDModel, CommonTimedModel):
    settlement = models.ForeignKey(
        TicketSettlement, on_delete=models.CASCADE, related_name="items"
    )
    dish_order = models.ForeignKey(
        DishOrder, on_delete=models.PROTECT, related_name="settlement_items"
    )
    dish_order_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.FloatField()  # quanto deste item foi liquidado
    charged_half_portion = models.BooleanField(null=True, blank=True)

    @property
    def total_taxes(self):
        dish = self.dish_order.dish_or_custom_dish
        national_percentage_tax = dish.ncm.national_tax
        state_percentage_tax = dish.ncm.state_tax
        municipal_percentage_tax = dish.ncm.municipal_tax
        total_percentage = (
            national_percentage_tax + state_percentage_tax + municipal_percentage_tax
        ) / Decimal("100")
        taxable_value = Decimal(str(self.dish_order_price)) * Decimal(
            str(self.quantity)
        )
        total_taxes = taxable_value * total_percentage
        return Decimal(total_taxes)

    def save(self, *args, **kwargs):
        # Calcula delta para não descontar duas vezes em atualizações
        previous_quantity = (
            TicketSettlementItem.objects.get(pk=self.pk).quantity if self.pk else 0
        )
        delta = float(str(self.quantity)) - float(str(previous_quantity))
        available = self.dish_order.quantity + previous_quantity
        if self.quantity > available:
            raise ValidationError(
                "Quantidade liquidada maior que o saldo do item do pedido."
            )

        result = super().save(*args, **kwargs)

        if delta:
            self.dish_order.quantity -= delta
            self.dish_order.save(update_fields=["quantity", "updated_at"])
            self.settlement.ticket.refresh_status_from_orders()

        return result


class OrderDraft(CommonTimedModel):
    class Status(models.TextChoices):
        PROCESSING = 'processing', 'Processando'
        AWAITING = 'awaiting_confirmation', 'Aguardando confirmação'
        CONFIRMED = 'confirmed', 'Confirmado'
        CANCELLED = 'cancelled', 'Cancelado'
        EXPIRED = 'expired', 'Expirado'
        FAILED = 'failed', 'Falhou'

    source = models.OneToOneField('telegram.TelegramUpdate', on_delete=models.PROTECT, related_name='draft')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    chat_id = models.BigIntegerField()
    source_message_id = models.BigIntegerField()
    summary_message_id = models.BigIntegerField(null=True, blank=True)
    transcript = models.TextField(blank=True)
    parsed_payload = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PROCESSING)
    expires_at = models.DateTimeField(null=True, blank=True)
    ticket = models.ForeignKey(Ticket, null=True, blank=True, on_delete=models.PROTECT)
    order = models.OneToOneField(Order, null=True, blank=True, on_delete=models.PROTECT)
    failure_code = models.CharField(max_length=100, blank=True)
    delivered_status = models.CharField(max_length=24, blank=True)
    delivery_lease_until = models.DateTimeField(null=True, blank=True)


class TicketCloseDraft(CommonTimedModel):
    class Status(models.TextChoices):
        PROCESSING = 'processing', 'Processando'
        AWAITING = 'awaiting_confirmation', 'Aguardando confirmação'
        SETTLING = 'settling', 'Fechando'
        CONFIRMED = 'confirmed', 'Confirmado'
        CANCELLED = 'cancelled', 'Cancelado'
        EXPIRED = 'expired', 'Expirado'
        FAILED = 'failed', 'Falhou'
        NEEDS_REVIEW = 'needs_review', 'Requer conferência'

    source = models.OneToOneField('telegram.TelegramUpdate', on_delete=models.PROTECT, related_name='close_draft')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    chat_id = models.BigIntegerField()
    source_message_id = models.BigIntegerField()
    summary_message_id = models.BigIntegerField(null=True, blank=True)
    transcript = models.TextField(blank=True)
    ticket = models.ForeignKey(Ticket, null=True, blank=True, on_delete=models.PROTECT)
    table_number = models.PositiveIntegerField(null=True, blank=True)
    is_outside = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PROCESSING)
    expires_at = models.DateTimeField(null=True, blank=True)
    settlement = models.OneToOneField(TicketSettlement, null=True, blank=True, on_delete=models.PROTECT)
    failure_code = models.CharField(max_length=100, blank=True)
    delivered_status = models.CharField(max_length=24, blank=True)
    delivery_lease_until = models.DateTimeField(null=True, blank=True)
    settling_since = models.DateTimeField(null=True, blank=True)


class OrderDispatch(CommonTimedModel):
    """Durable intent to publish operational effects, saved with the order."""
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name='dispatch')
    notification_enqueued = models.BooleanField(default=False)
    kitchen_enqueued = models.BooleanField(default=False)
    bar_enqueued = models.BooleanField(default=False)
