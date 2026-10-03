from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator


class Money(BaseModel):
    model_config = ConfigDict(frozen=True)
    amount_cents: StrictInt
    currency: str = Field(min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        if v != v.upper():
            raise ValueError("currency must be an upper-case ISO code")
        return v


def format_money(amount_cents: int, currency: str = "USD") -> str:
    sign = "-" if amount_cents < 0 else ""
    a = abs(amount_cents)
    sym = "$" if currency == "USD" else currency + " "
    return f"{sign}{sym}{a // 100}.{a % 100:02d}"
