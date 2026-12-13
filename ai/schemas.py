"""Provider-neutral data contracts. These do not authorize an order."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MenuOption(Contract):
    id: UUID
    choices: dict[str, str]
    default_id: UUID | None = None


class MenuDish(Contract):
    id: UUID
    name: str
    options: list[MenuOption] = Field(default_factory=list)


class MenuSnapshot(Contract):
    dishes: list[MenuDish]


class ParsedItem(Contract):
    dish_id: UUID
    quantity: Decimal = Field(gt=0, allow_inf_nan=False)
    note: str | None = None
    side_dish_ids: list[UUID] = Field(default_factory=list)


class ParseResult(Contract):
    status: Literal["ready", "needs_retry"]
    table_number: int | None = Field(default=None, gt=0)
    is_outside: bool | None = None
    items: list[ParsedItem] = Field(default_factory=list)
    general_note: str | None = None
    reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_rejected_items(cls, data):
        # Rejections cannot authorize an order; providers may encode no items as null.
        if (
            isinstance(data, dict)
            and data.get("status") == "needs_retry"
            and data.get("items", []) is None
        ):
            return {**data, "items": []}
        return data

    @model_validator(mode="after")
    def complete_or_rejected(self):
        if self.status == "ready":
            if (
                self.table_number is None
                or self.is_outside is None
                or not self.items
                or self.reason
            ):
                raise ValueError("Ready requires a complete single-table order")
        elif (
            not self.reason
            or self.items
            or self.table_number is not None
            or self.is_outside is not None
            or self.general_note is not None
        ):
            raise ValueError(
                "Rejected interpretation must not contain executable order data"
            )
        return self
