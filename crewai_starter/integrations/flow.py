"""CrewAI Flow carries only a request identifier, not secrets or payloads."""
from pydantic import BaseModel
from crewai.flow.flow import Flow, start
from .store import execute


class IntegrationState(BaseModel):
    request_id: str = ""


class IntegrationFlow(Flow[IntegrationState]):
    @start()
    def execute_approved(self):
        execute(self.state.request_id)
