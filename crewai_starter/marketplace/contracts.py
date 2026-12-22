"""Parameter-free published blueprints; tenant bindings are supplied at install."""
from typing import Annotated, Literal
from pydantic import Field, model_validator, field_validator
from ..automation.contracts import Strict, RecordId, Workflow, AutomationRequest
from ..platform.contracts import Template, JobRequest
from ..processes.contracts import BranchStep, ApprovalStep, EndStep, ProcessRequest
from ..workflows.contracts import Draft

Slug=Annotated[str,Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")]
Release=Annotated[int,Field(strict=True,ge=1,le=100)]
Category=Literal["legal","technical","finance","commercial","administration","architecture","projects","marketing","quality","knowledge"]


class Audience(Strict):
    all_tenants: bool=Field(strict=True)
    tenants: tuple[RecordId,...]=Field(default=(),max_length=32)
    plans: tuple[RecordId,...]=Field(default=(),max_length=32)

    @model_validator(mode="after")
    def exact(self):
        if self.all_tenants==bool(self.tenants) or len(set(self.tenants))!=len(self.tenants) or len(set(self.plans))!=len(self.plans):
            raise ValueError("Choose explicit all-tenants or an exact tenant allowlist.")
        return self


class AutomationBlueprint(Strict):
    kind: Literal["automation"]
    id: RecordId
    workflow: Workflow
    next: RecordId


class AgentBlueprint(Strict):
    kind: Literal["agent"]
    id: RecordId
    template: Template
    next: RecordId


BlueprintStep=Annotated[AutomationBlueprint|AgentBlueprint|BranchStep|ApprovalStep|EndStep,Field(discriminator="kind")]


class AutomationBinding(Strict):
    kind: Literal["automation"]
    step_id: RecordId
    automation: AutomationRequest


class AgentBinding(Strict):
    kind: Literal["agent"]
    step_id: RecordId
    topic: str=Field(min_length=1,max_length=500)

    @field_validator("topic")
    @classmethod
    def nonempty(cls,v):
        if not v.strip():
            raise ValueError("Topic required.")
        return v.strip()


Binding=Annotated[AutomationBinding|AgentBinding,Field(discriminator="kind")]


class Package(Strict):
    slug: Slug
    version: Release
    title: str=Field(min_length=1,max_length=120)
    summary: str=Field(min_length=1,max_length=500)
    category: Category
    audience: Audience
    steps: tuple[BlueprintStep,...]=Field(min_length=2,max_length=12)

    @field_validator("title","summary")
    @classmethod
    def clean(cls,value):
        value=value.strip()
        if not value or any(ord(c)<32 for c in value):
            raise ValueError("Invalid catalog metadata.")
        return value

    @property
    def requires_agent(self):
        return any(isinstance(s,AgentBlueprint) for s in self.steps)

    @model_validator(mode="after")
    def graph(self):
        # Compile synthetic, non-persisted bindings solely to validate topology.
        self.compile(self.synthetic_bindings())
        return self

    def synthetic_bindings(self):
        result=[]
        for s in self.steps:
            if isinstance(s,AutomationBlueprint):
                record={"record_id":"validation"}
                if s.workflow=="document_intake":
                    record.update(category="other",metadata_complete=False)
                elif s.workflow=="invoice_reconciliation":
                    record.update(expected_cents=0,received_cents=0)
                else:
                    record.update(consent_to_contact=False,qualified=False)
                result.append(AutomationBinding(kind="automation",step_id=s.id,
                    automation=AutomationRequest.model_validate({"batch":{"workflow":s.workflow,"records":[record]}})))
            elif isinstance(s,AgentBlueprint):
                result.append(AgentBinding(kind="agent",step_id=s.id,topic="Topology validation only"))
        return tuple(result)

    def compile(self,bindings):
        expected={s.id:s for s in self.steps if isinstance(s,(AutomationBlueprint,AgentBlueprint))}
        supplied={b.step_id:b for b in bindings}
        if len(supplied)!=len(bindings) or set(supplied)!=set(expected):
            raise ValueError("Exactly one input binding per configurable step is required.")
        steps=[]
        for s in self.steps:
            if isinstance(s,AutomationBlueprint):
                b=supplied[s.id]
                if not isinstance(b,AutomationBinding) or b.automation.batch.workflow!=s.workflow:
                    raise ValueError("Automation binding must match the published rule.")
                steps.append({"kind":"automation","id":s.id,"automation":b.automation.model_dump(mode="json"),"next":s.next})
            elif isinstance(s,AgentBlueprint):
                b=supplied[s.id]
                if not isinstance(b,AgentBinding):
                    raise ValueError("Agent binding must match the published step.")
                job=JobRequest(template=s.template,topic=b.topic)
                steps.append({"kind":"agent","id":s.id,"job":job.model_dump(mode="json"),"next":s.next})
            else:
                steps.append(s.model_dump(mode="json"))
        request=ProcessRequest.model_validate({"event_id":"marketplace_validation","steps":steps})
        return Draft(title=self.title,steps=request.steps)


class Ref(Strict):
    slug: Slug
    version: Release


class Install(Ref):
    event_id: RecordId
    bindings: tuple[Binding,...]=Field(min_length=1,max_length=12)
