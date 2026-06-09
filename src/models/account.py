from pydantic import BaseModel, field_validator

VALID_ROOTS = frozenset({"Assets", "Liabilities", "Equity", "Income", "Expenses"})


class AccountName(BaseModel):
    root: str
    parts: tuple[str, ...]

    @field_validator("root")
    @classmethod
    def root_must_be_valid(cls, v: str) -> str:
        if v not in VALID_ROOTS:
            raise ValueError(f"Root must be one of {sorted(VALID_ROOTS)}")
        return v

    @field_validator("parts")
    @classmethod
    def parts_must_be_nonempty(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if not v:
            raise ValueError("Account must have at least one sub-category after root")
        for part in v:
            if not part:
                raise ValueError("Account parts cannot be empty")
        return v

    @classmethod
    def from_string(cls, name: str) -> "AccountName":
        segments = name.split(":")
        if len(segments) < 2:
            raise ValueError(f"Account name must have at least 2 segments: {name}")
        return cls(root=segments[0], parts=tuple(segments[1:]))

    def to_string(self) -> str:
        return ":".join([self.root, *self.parts])

    def __str__(self) -> str:
        return self.to_string()
