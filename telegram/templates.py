from html import escape

from menu.models import Dish, SideDish
from orders.models import OrderDraft

RETRY_AUDIO = (
    "Não foi possível interpretar o pedido com segurança. Envie um novo áudio."
)
TECHNICAL_ERROR = (
    "Não foi possível processar o pedido no momento. Tente novamente em instantes."
)


class SummaryTooLong(ValueError):
    pass


def render_draft(draft: OrderDraft) -> tuple[str, dict]:
    data = draft.parsed_payload
    table = ("R" if data["is_outside"] else "") + str(data["ticket"])
    lines = [f"<b>Confira o pedido — Mesa {table}</b>"]
    for item in data["dishes"]:
        name = Dish.objects.get(uuid=item["dish_uuid"]).name
        line = f"• {escape(str(item['amount']))}x {escape(name)}"
        sides = [
            SideDish.objects.get(uuid=s["side_dish_uuid"]).name
            for s in item.get("side_dishes", [])
        ]
        if sides:
            line += " — " + escape(", ".join(sides))
        if item.get("dish_note"):
            line += " — Obs: " + escape(item["dish_note"])
        lines.append(line)
    if data.get("general_note"):
        lines.append("Obs geral: " + escape(data["general_note"]))
    lines.append("Confirme em até 10 minutos.")
    text = "\n".join(lines)
    if len(text) > 4000:
        raise SummaryTooLong("Summary exceeds Telegram limit")
    return text, {
        "inline_keyboard": [
            [
                {
                    "text": "Confirmar",
                    "callback_data": f"order:confirm:{draft.pk}:{draft.version}",
                },
                {
                    "text": "Cancelar",
                    "callback_data": f"order:cancel:{draft.pk}:{draft.version}",
                },
            ]
        ]
    }


def render_closed_draft(draft: OrderDraft) -> tuple[str, dict]:
    text, _ = render_draft(draft)
    summary = text.rsplit("\n", 1)[0]
    return f"{summary}\n{render_result(draft)}", {
        "inline_keyboard": [
            [
                {"text": "Confirmar", "disabled": {}},
                {"text": "Cancelar", "disabled": {}},
            ]
        ]
    }


def render_result(draft: OrderDraft) -> str:
    if draft.status == OrderDraft.Status.CONFIRMED:
        return f"Pedido {draft.order_id} confirmado."
    if draft.status == OrderDraft.Status.CANCELLED:
        return "Ordem cancelada"
    if draft.status == OrderDraft.Status.EXPIRED:
        return "Pedido expirado. Envie um novo áudio."
    if draft.failure_code == "missing_table":
        return "Refaça o pedido e informe o número da mesa"
    if draft.failure_code in {
        "interpretation",
        "item",
        "side_dish",
        "ticket_changed",
        "menu_changed",
        "summary_too_long",
    }:
        return RETRY_AUDIO
    return TECHNICAL_ERROR
