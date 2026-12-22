"""Operator-owned commercial references and explicit pilot attestations."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

ID=Annotated[str,Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Feature=Literal["portal","identity","billing","workflows","marketplace","operations","incidents","integrations"]


class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True,frozen=True)


class Checklist(Strict):
    contract_reviewed: bool=False
    data_access_reviewed: bool=False
    acceptance_tests_passed: bool=False
    rollback_exercised: bool=False
    support_owner_assigned: bool=False


class Account(Strict):
    tenant: ID
    contract_ref: ID
    stage: Literal["evaluation","pilot","service","paused"]
    required_features: list[Feature]=Field(default_factory=list,max_length=8)
    checklist: Checklist=Field(default_factory=Checklist)

    @model_validator(mode="after")
    def unique_features(self):
        if len(set(self.required_features))!=len(self.required_features):
            raise ValueError("Duplicate required feature.")
        return self


class Profile(Strict):
    version: Literal[1]=1
    accounts: list[Account]=Field(min_length=1,max_length=32)

    @model_validator(mode="after")
    def unique_accounts(self):
        if len({a.tenant for a in self.accounts})!=len(self.accounts):
            raise ValueError("Duplicate tenant.")
        if len({a.contract_ref for a in self.accounts})!=len(self.accounts):
            raise ValueError("Duplicate contract reference.")
        return self


class Period(Strict):
    days: Literal[1,7,30]=7
