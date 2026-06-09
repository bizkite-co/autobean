from decimal import Decimal

from pydantic import BaseModel, field_validator


class Amount(BaseModel):
    number: Decimal
    currency: str = "USD"

    @field_validator("currency")
    @classmethod
    def currency_must_be_uppercase(cls, v: str) -> str:
        if not v.isupper():
            raise ValueError("Currency must be uppercase")
        return v
