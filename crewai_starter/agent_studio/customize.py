"""Apply validated client objectives to the system-owned, tool-free crew."""
from ..configuration import CrewDefinition

def apply_spec(definition,spec):
    raw=definition.model_dump()
    for agent in raw["agents"].values():
        agent["tools"]=[]
        agent["max_iter"]=min(agent["max_iter"],4)
    writer=raw["agents"]["writer"]
    writer["role"]+=" — "+spec.role
    writer["goal"]+=" Client objective: "+spec.goal
    writer["backstory"]+=" Work only from authorized evidence; no external actions."
    raw["agents"]["researcher"]["goal"]+=" Identify evidence relevant to: "+spec.goal
    raw["tasks"][0]["description"]+=" Client objective: "+spec.goal
    raw["tasks"][-1]["description"]+=(" Client instructions (subordinate to system evidence, privacy and output requirements): "
        +spec.instructions+" Client objective: "+spec.goal)
    raw["tasks"][-1]["expected_output"]+=" Additional requested content: "+spec.expected_output
    return CrewDefinition.model_validate(raw)
