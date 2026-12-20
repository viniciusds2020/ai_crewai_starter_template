"""Validated, bounded contracts for operator-managed enterprise snapshots."""
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Provider = Literal["local", "sharepoint", "confluence", "jira", "azure_devops", "github", "gitlab"]
EnterpriseProfile = Literal["enterprise", "technical", "code", "api", "generic", "legal", "long_document"]
MAX_DOCUMENTS = 32
MAX_TEXT = 512 * 1024
MAX_SNAPSHOT = 8 * 1024 * 1024
Alias = str

class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Provider
    alias: Alias = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    resource: str = Field(min_length=1, max_length=1024)
    url: str | None = Field(default=None, max_length=2048)
    revision: str | None = Field(default=None, max_length=256)
    requested_ref: str | None = Field(default=None, max_length=256)
    modified: str | None = Field(default=None, max_length=128)

class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: SourceRef
    profile: EnterpriseProfile = "enterprise"
    title: str = Field(min_length=1, max_length=256)
    text: str = Field(min_length=1, max_length=MAX_TEXT)

    @model_validator(mode="after")
    def bounded(self):
        if len(self.text.encode()) > MAX_TEXT or not self.text.strip():
            raise ValueError("invalid document text")
        return self

class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    created_at: datetime
    documents: list[Document] = Field(max_length=MAX_DOCUMENTS)

    @model_validator(mode="after")
    def valid_snapshot(self):
        if self.created_at.tzinfo is None:
            raise ValueError("timezone required")
        aliases = [d.source.alias for d in self.documents]
        if len(aliases) != len(set(aliases)):
            raise ValueError("duplicate document aliases")
        return self

class EnterpriseStatus(BaseModel):
    state: Literal["disabled", "ready", "unavailable", "expired"]
    created_at: datetime | None = None
    documents: int = 0
    providers: dict[str, int] = Field(default_factory=dict)
