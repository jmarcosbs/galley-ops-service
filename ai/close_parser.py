"""Conservative routing and table extraction for total bill closure."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai.model_factory import build_order_model
from ai.table_area import resolve_table_area


_CLOSE_INTENT = re.compile(
    r"\b(?:fech(?:ar|a|e|amento)|encerr(?:ar|a|e)|finaliz(?:ar|a|e))\b.{0,40}\b(?:conta|mesa)\b"
    r"|\b(?:conta|mesa)\b.{0,25}\b(?:fech(?:ar|a|e)|encerr(?:ar|a|e)|finaliz(?:ar|a|e))\b",
    re.IGNORECASE,
)


def is_close_request(text: str) -> bool:
    return bool(_CLOSE_INTENT.search(text)) and not bool(
        re.search(r"\b(?:n[aã]o|sem)\s+(?:quero\s+)?fech", text, re.IGNORECASE)
    )


class CloseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ready", "needs_retry"]
    table_number: int | None = Field(default=None, gt=0)
    is_outside: bool | None = None
    reason: Literal["missing_table", "ambiguous_table", "not_total", "unclear"] | None = (
        None
    )

    @model_validator(mode="after")
    def valid_result(self):
        if self.status == "ready":
            if self.table_number is None or self.is_outside is None or self.reason:
                raise ValueError("Fechamento exige uma única mesa identificada")
        elif (
            not self.reason
            or self.table_number is not None
            or self.is_outside is not None
        ):
            raise ValueError("Resultado incerto não pode identificar mesa")
        return self


def parse_close_request(text: str) -> CloseResult:
    model = build_order_model().with_structured_output(
        CloseResult, method="function_calling"
    )
    result = model.invoke(
        [
            (
                "system",
                "Identifique somente pedidos de fechamento TOTAL da conta de uma "
                "única mesa. R2 significa mesa externa 2. Nunca invente número ou "
                "área. Se faltar mesa, retorne needs_retry/missing_table; se houver "
                "várias mesas, ambiguous_table; se for parcial, not_total; nos "
                "demais casos incertos, unclear. Uma mesa sem prefixo R é interna.",
            ),
            ("human", text),
        ]
    )
    result = CloseResult.model_validate(result)
    if result.status == "ready":
        outside = resolve_table_area(text)
        if outside is None:
            return CloseResult(status="needs_retry", reason="ambiguous_table")
        result = result.model_copy(update={"is_outside": outside})
    return result
