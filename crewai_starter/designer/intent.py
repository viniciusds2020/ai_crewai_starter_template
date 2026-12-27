"""Bounded proposal language, intentionally not an executable graph."""
from typing import Literal,Annotated
from pydantic import BaseModel,ConfigDict,Field

Rule=Literal["document_intake","invoice_reconciliation","lead_triage"]
NativeTemplate=Literal["knowledge_briefing","legal_research","technical_runbook","enterprise_analysis","document_summary",
 "workforce_commercial","workforce_finance","workforce_administration","workforce_architecture","workforce_projects","workforce_marketing","workforce_quality"]
Blocker=Literal["external_action","schedule","dynamic_mapping","multiple_rules","unknown_rule","ambiguous_agent","unsupported_process","permission","conflict"]
class Intent(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True,str_strip_whitespace=True)
    title:str=Field(min_length=1,max_length=120)
    rule:Rule|None
    agent_template:NativeTemplate|None
    objective:str|None=Field(default=None,max_length=500)
    blockers:tuple[Blocker,...]=Field(default=(),max_length=9)
    notes:tuple[Annotated[str,Field(min_length=1,max_length=240)],...]=Field(default=(),max_length=4)
