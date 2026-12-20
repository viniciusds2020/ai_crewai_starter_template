"""Load and validate declarative agent and task definitions."""
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .settings import ConfigurationError

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parent / "config"


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AgentDefinition(Definition):
    role: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    backstory: str = Field(min_length=1)
    tools: list[Literal["web_search"]] = Field(default_factory=list)
    max_iter: int = Field(default=6, ge=1, le=30)


class TaskDefinition(Definition):
    name: str = Field(min_length=1)
    agent: str = Field(min_length=1)
    description: str = Field(min_length=1)
    expected_output: str = Field(min_length=1)
    context: list[str] = Field(default_factory=list)
    output: Literal["text", "research_report", "article"] = "text"


class CrewDefinition(Definition):
    agents: dict[str, AgentDefinition] = Field(min_length=1)
    tasks: list[TaskDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_references(self):
        seen = set()
        for task in self.tasks:
            if task.name in seen:
                raise ValueError("Duplicate task names are not permitted.")
            if task.agent not in self.agents:
                raise ValueError("Each task must reference a configured agent.")
            if any(name not in seen for name in task.context):
                raise ValueError("Task context must reference earlier tasks only.")
            seen.add(task.name)
        if self.tasks[-1].output != "article":
            raise ValueError("The final task must produce an article.")
        return self


def load_definition(directory: Path = DEFAULT_CONFIG_DIR) -> CrewDefinition:
    """Validate all configuration before constructing the LLM or running tools."""
    directory = Path(directory)
    try:
        agents = yaml.safe_load((directory / "agents.yaml").read_text(encoding="utf-8"))
        tasks = yaml.safe_load((directory / "tasks.yaml").read_text(encoding="utf-8"))
        return CrewDefinition.model_validate({"agents": agents, "tasks": tasks})
    except ValidationError as exc:
        # Avoid echoing arbitrary YAML values or secrets in error output.
        issues = "; ".join(
            ".".join(map(str, issue["loc"])) + ": " + issue["msg"]
            for issue in exc.errors(include_input=False, include_url=False)
        )
        raise ConfigurationError(f"Invalid crew configuration: {issues}") from None
    except (OSError, UnicodeError, yaml.YAMLError):
        raise ConfigurationError("Could not read agents.yaml and tasks.yaml.") from None
