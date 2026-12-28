"""Strict, bounded integration proposals and operator-owned destinations."""
from datetime import datetime, timezone
from typing import Annotated, Literal
import re
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Kind = Literal["gmail_draft", "outlook_draft", "teams_message", "hubspot_task", "odoo_order_count", "slack_webhook"]
ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Email = Annotated[str, Field(pattern=r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$", max_length=254)]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
Subject = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[^\x00-\x1f\x7f]+$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Destination(Strict):
    alias: ID
    kind: Kind
    credential_env: str = Field(pattern=r"^STARTER_INTEGRATION_[A-Z0-9_]{1,80}_TOKEN$")
    requesters: tuple[ID, ...] = Field(min_length=1, max_length=32)
    reviewers: tuple[ID, ...] = Field(min_length=1, max_length=32)
    recipient: Email | None = None
    team_id: str | None = Field(default=None, pattern=r"^[a-fA-F0-9-]{36}$")
    channel_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9:@._-]{1,200}$")
    hubspot_owner: str | None = Field(default=None, pattern=r"^[0-9]{1,30}$")
    slack_channel_label: str | None = Field(default=None, min_length=1, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$")
    odoo_origin: str | None = Field(default=None, max_length=253)
    odoo_database: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,80}$")

    @model_validator(mode="after")
    def exact(self):
        if (len(set(self.requesters)) != len(self.requesters) or
                len(set(self.reviewers)) != len(self.reviewers) or set(self.requesters) & set(self.reviewers)):
            raise ValueError("Requester and reviewer grants must be disjoint.")
        fields = {"recipient", "team_id", "channel_id", "hubspot_owner", "odoo_origin", "odoo_database", "slack_channel_label"}
        required = {
            "gmail_draft": {"recipient"}, "outlook_draft": {"recipient"},
            "teams_message": {"team_id", "channel_id"}, "hubspot_task": {"hubspot_owner"},
            "odoo_order_count": {"odoo_origin", "odoo_database"},
            "slack_webhook": {"slack_channel_label"},
        }[self.kind]
        if {f for f in fields if getattr(self, f) is not None} != required:
            raise ValueError("Invalid destination fields.")
        if self.odoo_origin:
            # Operator-controlled Odoo SaaS hostname only; no arbitrary URLs,
            # custom ports, credentials, IP addresses, redirects or paths.
            if not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.odoo\.com", self.odoo_origin):
                raise ValueError("Use an explicit HTTPS Odoo SaaS origin.")
        return self

    def preview(self):
        return self.model_dump(exclude={"credential_env", "requesters", "reviewers"}, exclude_none=True)


class EmailDraft(Strict):
    kind: Literal["gmail_draft", "outlook_draft"]
    subject: Subject
    body: Text


class TeamsMessage(Strict):
    kind: Literal["teams_message"]
    body: Text


class SlackWebhook(Strict):
    kind: Literal["slack_webhook"]
    body: Text


class HubspotTask(Strict):
    kind: Literal["hubspot_task"]
    subject: Subject
    body: Text
    due_at: datetime

    @field_validator("due_at")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError("Timezone required.")
        return value.astimezone(timezone.utc)


class OdooCount(Strict):
    kind: Literal["odoo_order_count"]
    state: Literal["draft", "sent", "sale", "cancel"]


Payload = Annotated[EmailDraft | TeamsMessage | SlackWebhook | HubspotTask | OdooCount, Field(discriminator="kind")]


class Proposal(Strict):
    event_id: ID
    destination: ID
    payload: Payload


class Ref(Strict):
    request_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Decision(Ref):
    decision: Literal["approve", "reject"]
    review_digest: Digest
