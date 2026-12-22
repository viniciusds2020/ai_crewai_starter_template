"""Operator-owned alert destinations and bounded client commands."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Scope = Annotated[str, Field(pattern=r"^(@deployment|[A-Za-z0-9_-]{1,64})$")]
Secret = Annotated[str, Field(pattern=r"^STARTER_ALERT_[A-Z0-9_]{1,80}$")]
Email = Annotated[str, Field(pattern=r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$",max_length=254)]


class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid", strict=True, frozen=True)


class Route(Strict):
    alias: ID
    scope: Scope
    channel: Literal["slack","teams","email"]
    secret_env: Secret
    recipient: Email | None = None
    sender: Email | None = None
    smtp_host: str | None = Field(default=None,pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
    smtp_port: Literal[587,465] | None = None
    smtp_user: str | None = Field(default=None,min_length=1,max_length=254,pattern=r"^[^\x00-\x1f\x7f]+$")

    @model_validator(mode="after")
    def exact(self):
        fields=(self.recipient,self.sender,self.smtp_host,self.smtp_port,self.smtp_user)
        if self.channel=="email" and any(v is None for v in fields):
            raise ValueError("SMTP configuration required.")
        if self.channel!="email" and any(v is not None for v in fields):
            raise ValueError("Webhook routes cannot contain SMTP fields.")
        return self


class Profile(Strict):
    failure_slots: int = Field(default=2,ge=1,le=12)
    recovery_slots: int = Field(default=2,ge=1,le=12)
    report_days: Literal[1,7,30] = 1
    routes: list[Route] = Field(default_factory=list,max_length=64)

    @model_validator(mode="after")
    def unique(self):
        if len({r.alias for r in self.routes}) != len(self.routes):
            raise ValueError("Duplicate notification alias.")
        if len({r.secret_env for r in self.routes}) != len(self.routes):
            raise ValueError("Notification secret references must be distinct.")
        return self


class Ref(Strict):
    incident_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
