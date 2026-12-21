"""Bounded integer BRL pricing, frozen per tenant and UTC calendar month."""
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, model_validator

Period = Annotated[str, Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")]
Count = Annotated[int,Field(strict=True,ge=0,le=1_000_000_000)]
Cents = Annotated[int,Field(strict=True,ge=0,le=1_000_000)]
Code = Annotated[str,Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True)


class Rate(Strict):
    included: Count
    overage_brl_cents: Cents


class Tariff(Strict):
    code: Code
    monthly_fee_brl_cents: Cents
    agent_jobs: Rate
    automation_records: Rate
    process_runs: Rate
    # Operator-supplied accounting conversion, not live exchange rate.
    fx_micro_brl_per_usd: Annotated[int,Field(strict=True,ge=1,le=100_000_000)] | None = None


class Pricing(Strict):
    version: Annotated[int,Field(strict=True,ge=1,le=1)]=1
    plans: tuple[Tariff,...]=Field(min_length=1,max_length=32)

    @model_validator(mode="after")
    def unique(self):
        if len({p.code for p in self.plans})!=len(self.plans):
            raise ValueError("Duplicate tariff.")
        return self


class PeriodRef(Strict):
    period: Period
