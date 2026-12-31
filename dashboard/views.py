from __future__ import annotations

from datetime import date, datetime, time, timedelta
from calendar import monthrange
from decimal import Decimal
import logging

from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponseBadRequest
from django.shortcuts import render
from django.db.models import Count, Sum, Q, OuterRef, Subquery, FloatField, Value
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from orders.models import DishOrder, Order, TicketSettlement, TicketSettlementItem
from printer.service import PrintService


logger = logging.getLogger(__name__)


class DashboardSummaryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        self._ensure_superuser(request)

        start_date, end_date = self._resolve_period(
            request.query_params.get("date"),
            request.query_params.get("start_date"),
            request.query_params.get("end_date"),
        )
        summary = self._build_summary(start_date, end_date)
        return Response(summary, status=status.HTTP_200_OK)

    def _resolve_printed_by(self, user) -> str:
        if not user:
            return ""

        full_name = ""
        get_full_name = getattr(user, "get_full_name", None)
        if callable(get_full_name):
            full_name = get_full_name() or ""
        full_name = full_name.strip()

        if full_name:
            return full_name

        username = getattr(user, "username", "") or ""
        if username:
            return str(username).strip()

        return str(user)

    def _ensure_superuser(self, request: Request) -> None:
        if not request.user.is_superuser:
            raise PermissionDenied("Apenas superusuários podem acessar o dashboard.")

    def _build_summary(self, start_date: date, end_date: date) -> dict:
        start, end = self._range_boundaries(start_date, end_date)
        settlements_qs = self._get_settlements_queryset(start, end)
        aggregates = self._aggregate_metrics(settlements_qs)

        settlements = [
            {
                "uuid": str(settlement.uuid),
                "ticket_number": settlement.ticket.number,
                "ticket_label": settlement.ticket.table_label,
                "is_outside": settlement.ticket.is_outside,
                "final_value": float(settlement.final_value),
                "additions_value": float(settlement.additions_value),
                "created_at": settlement.created_at.isoformat(),
            }
            for settlement in settlements_qs
        ]

        return {
            "date": start_date.isoformat(),
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "total_sales": float(aggregates["total_sales"]),
            "total_additions": float(aggregates["total_additions"]),
            "total_tables": int(aggregates["tables_served"]),
            "daily_breakdown": self._daily_breakdown(settlements_qs),
            "settlements": settlements,
        }

    def _get_settlements_queryset(
        self, start: datetime, end: datetime
    ):
        return (
            TicketSettlement.objects.select_related("ticket")
            .filter(created_at__gte=start, created_at__lte=end, canceled=False)
            .order_by("-created_at")
        )

    def _resolve_target_date(self, date_param: str | None) -> date:
        if not date_param:
            return timezone.localdate()
        return self._parse_date(date_param, "data")

    def _resolve_period(
        self,
        date_param: str | None,
        start_param: str | None,
        end_param: str | None,
    ) -> tuple[date, date]:
        if start_param or end_param:
            if not start_param or not end_param:
                raise ValidationError(
                    "Informe as datas inicial e final para consultar o período."
                )
            start_date = self._parse_date(start_param, "data inicial")
            end_date = self._parse_date(end_param, "data final")
            if start_date > end_date:
                raise ValidationError(
                    "A data inicial deve ser menor ou igual à data final."
                )
            return start_date, end_date

        target_date = self._resolve_target_date(date_param)
        return target_date, target_date

    def _parse_date(self, date_str: str, field_label: str) -> date:
        try:
            return datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValidationError(
                f"Formato de data inválido para {field_label}. Use AAAA-MM-DD."
            ) from exc

    def _range_boundaries(self, start_date: date, end_date: date) -> tuple[datetime, datetime]:
        start = datetime.combine(start_date, time.min)
        end = datetime.combine(end_date, time.max)
        if timezone.is_naive(start):
            start = timezone.make_aware(start)
            end = timezone.make_aware(end)
        return start, end

    def _aggregate_metrics(self, queryset):
        return queryset.aggregate(
            total_sales=Coalesce(Sum("final_value"), Decimal("0")),
            total_additions=Coalesce(Sum("additions_value"), Decimal("0")),
            tables_served=Count("id"),
        )

    def _daily_breakdown(self, queryset):
        breakdown: dict[date, dict[str, Decimal | int]] = {}
        for settlement in queryset:
            created_at = getattr(settlement, "created_at", None)
            additions_value = getattr(settlement, "additions_value", None)
            if not created_at:
                continue
            local_date = timezone.localtime(created_at).date()
            data = breakdown.setdefault(
                local_date, {"total_additions": Decimal("0"), "tables": 0}
            )
            data["total_additions"] += additions_value or Decimal("0")
            data["tables"] += 1

        tzinfo = timezone.get_current_timezone()
        normalized = []
        for day, values in sorted(breakdown.items()):
            localized_day = datetime.combine(day, time.min)
            if timezone.is_naive(localized_day):
                localized_day = timezone.make_aware(localized_day, tzinfo)
            else:
                localized_day = localized_day.astimezone(tzinfo)
            normalized.append(
                {
                    "date": localized_day.isoformat(),
                    "total_additions": float(values["total_additions"]),
                    "total_tables": int(values["tables"]),
                }
            )
        return normalized


class DashboardAdditionsPrintView(DashboardSummaryView):
    def post(self, request: Request) -> Response:
        self._ensure_superuser(request)

        payload = request.data if hasattr(request, "data") else {}
        if not hasattr(payload, "get"):
            payload = {}

        date_param = payload.get("date") or request.query_params.get("date")
        start_param = payload.get("start_date") or request.query_params.get("start_date")
        end_param = payload.get("end_date") or request.query_params.get("end_date")

        start_date, end_date = self._resolve_period(date_param, start_param, end_param)
        start_dt, end_dt = self._range_boundaries(start_date, end_date)
        settlements_qs = self._get_settlements_queryset(start_dt, end_dt)
        aggregates = self._aggregate_metrics(settlements_qs)
        daily_breakdown = self._daily_breakdown(settlements_qs)
        printed_by = self._resolve_printed_by(request.user)

        printer_service = PrintService()
        try:
            success, printer_status, printer_response = (
                printer_service.print_dashboard_summary(
                    start_date=start_date,
                    end_date=end_date,
                    total_additions=aggregates["total_additions"],
                    total_tables=int(aggregates["tables_served"]),
                    daily_breakdown=daily_breakdown,
                    printed_by=printed_by,
                )
            )
        except Exception as exc:  # pragma: no cover
            logger.exception("Erro ao imprimir resumo dos 10%%: %s", exc)
            raise ValidationError("Erro ao enviar a impressão.")

        if not success:
            logger.error(
                "Falha ao imprimir resumo dos 10%% (status=%s, response=%s)",
                printer_status,
                printer_response,
            )
            raise ValidationError(
                "Não foi possível enviar a impressão. Tente novamente em instantes."
            )

        return Response(status=status.HTTP_202_ACCEPTED)




def kitchen_orders():
    return Order.objects.filter(
        Q(dish_orders__dish__department="kitchen")
        | Q(dish_orders__custom_dish__department="kitchen")
    )


def kitchen_item_ranking(day):
    # Settlement reduces the remaining quantity on DishOrder. Add back only
    # non-cancelled settlements to recover the quantity ordered.
    settled = (
        TicketSettlementItem.objects.filter(
            dish_order_id=OuterRef("pk"), settlement__canceled=False
        )
        .order_by()
        .values("dish_order_id")
        .annotate(total=Sum("quantity"))
        .values("total")
    )
    items = (
        DishOrder.objects.filter(order__created_at__date=day)
        .filter(Q(dish__department="kitchen") | Q(custom_dish__department="kitchen"))
        .annotate(settled_quantity=Coalesce(
            Subquery(settled, output_field=FloatField()), Value(0.0)
        ))
        .values("dish_id", "dish__name", "custom_dish_id", "custom_dish__name",
                "quantity", "settled_quantity")
    )
    ranking = {}
    for item in items:
        key = ("dish", item["dish_id"]) if item["dish_id"] else ("custom", item["custom_dish_id"])
        name = item["dish__name"] or item["custom_dish__name"]
        if key not in ranking:
            ranking[key] = {"name": name, "quantity": 0}
        ranking[key]["quantity"] += item["quantity"] + item["settled_quantity"]
    return sorted(ranking.values(), key=lambda row: (-row["quantity"], row["name"]))


def kitchen_daily_counts(start, end):
    rows = (
        kitchen_orders()
        .filter(created_at__date__gte=start, created_at__date__lt=end)
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(total=Count("pk", distinct=True))
    )
    return {row["day"]: row["total"] for row in rows}


def kitchen_month_chart(selected, previous, counts):
    previous_end = previous + timedelta(days=monthrange(previous.year, previous.month)[1])
    counts = {**counts, **kitchen_daily_counts(previous, previous_end)}
    current_days = monthrange(selected.year, selected.month)[1]
    previous_days = monthrange(previous.year, previous.month)[1]
    current = [counts.get(selected.replace(day=i), 0) for i in range(1, current_days + 1)]
    earlier = [counts.get(previous.replace(day=i), 0) for i in range(1, previous_days + 1)]
    length = max(current_days, previous_days)
    maximum = max(current + earlier + [0])
    step = max(1, (maximum + 3) // 4)

    def x(day):
        return 48 + (day - 1) * 680 / (length - 1)

    def points(values):
        return " ".join(
            f"{x(i):.1f},{210 - value * 190 / (step * 4):.1f}"
            for i, value in enumerate(values, 1)
        )

    labels = [i for i in (1, 5, 10, 15, 20, 25, 30) if i <= length]
    if length - labels[-1] >= 3:
        labels.append(length)
    return {
        "current_line": points(current), "previous_line": points(earlier),
        "ticks": [{"y": f"{210 - i * 190 / 4:.1f}", "value": i * step}
                  for i in range(5)],
        "labels": [{"x": f"{x(i):.1f}", "day": i} for i in labels],
        "rows": [{"day": i, "current": current[i - 1] if i <= current_days else None,
                  "previous": earlier[i - 1] if i <= previous_days else None}
                 for i in range(1, length + 1)],
    }


@staff_member_required
def kitchen_calendar(request):
    today = timezone.localdate()
    try:
        selected = date.fromisoformat(request.GET.get("month", today.strftime("%Y-%m")) + "-01")
        if not 2 <= selected.year <= 9998:
            raise ValueError
        day = date.fromisoformat(request.GET["day"]) if request.GET.get("day") else None
        if day and (day.year, day.month) != (selected.year, selected.month):
            raise ValueError
    except ValueError:
        return HttpResponseBadRequest("Mês ou dia inválido.")

    days_in_month = monthrange(selected.year, selected.month)[1]
    following = (selected + timedelta(days=days_in_month)).replace(day=1)
    previous = (selected - timedelta(days=1)).replace(day=1)
    year_start = date(selected.year, 1, 1)
    year_end = date(selected.year + 1, 1, 1)
    counts = kitchen_daily_counts(year_start, year_end)
    comparison = selected.replace(year=selected.year - 1)
    chart = kitchen_month_chart(selected, comparison, counts)
    cells = [None] * ((selected.weekday() + 1) % 7)
    for number in range(1, days_in_month + 1):
        current = selected.replace(day=number)
        cells.append({"number": number, "date": current.isoformat(),
                      "count": counts.get(current, 0), "today": current == today,
                      "selected": current == day})
    cells += [None] * (-len(cells) % 7)
    months = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
              "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro")
    monthly = [{"name": name, "month": f"{selected.year:04d}-{i:02d}",
                "count": sum(n for d, n in counts.items() if d.month == i),
                "selected": i == selected.month}
               for i, name in enumerate(months, 1)]
    monthly.sort(key=lambda row: (-row["count"], row["month"]))
    return render(request, "dashboard/kitchen_calendar.html", {
        "title": f"{months[selected.month - 1]} de {selected.year}",
        "year": selected.year, "month": selected.strftime("%Y-%m"),
        "previous": previous.strftime("%Y-%m"), "following": following.strftime("%Y-%m"),
        "cells": cells, "monthly": monthly, "day": day,
        "chart": chart, "previous_title": f"{months[comparison.month - 1]} de {comparison.year}",
        "ranking": kitchen_item_ranking(day) if day else [],
    })
