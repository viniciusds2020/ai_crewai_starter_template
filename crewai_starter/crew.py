"""Compose native CrewAI agents and tasks using validated YAML definitions."""
import os
from pathlib import Path

from .configuration import DEFAULT_CONFIG_DIR, load_definition
from .schemas import Article, ResearchReport
from .settings import ConfigurationError, Settings
from .tools import build_tools

OUTPUTS = {"text": None, "research_report": ResearchReport, "article": Article}


class InvalidArticleError(RuntimeError):
    """The crew finished without a validated article."""


def build_crew(
    topic: str, settings: Settings | None = None, *,
    verbose: bool = False, config_dir: Path = DEFAULT_CONFIG_DIR,
):
    if not topic.strip():
        raise ConfigurationError("Topic must not be empty.")
    definition = load_definition(config_dir)
    settings = settings or Settings.from_env()

    os.environ.setdefault("OTEL_SDK_DISABLED", "true")
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from crewai import Agent, Crew, LLM, Process, Task

    llm = LLM(
        model=f"groq/{settings.model}", api_key=settings.api_key,
        temperature=0.3, timeout=60,
    )
    registry = build_tools()
    agents = {
        name: Agent(
            role=spec.role, goal=spec.goal, backstory=spec.backstory,
            tools=[registry[key] for key in spec.tools], llm=llm,
            allow_delegation=False, max_iter=spec.max_iter, verbose=verbose,
        )
        for name, spec in definition.agents.items()
    }
    tasks = {}
    for spec in definition.tasks:
        tasks[spec.name] = Task(
            name=spec.name, description=spec.description, expected_output=spec.expected_output,
            agent=agents[spec.agent], context=[tasks[name] for name in spec.context],
            output_pydantic=OUTPUTS[spec.output],
        )
    return Crew(
        agents=list(agents.values()), tasks=list(tasks.values()),
        process=Process.sequential, verbose=verbose, share_crew=False,
    )


def run_article(
    topic: str, *, verbose: bool = False, config_dir: Path = DEFAULT_CONFIG_DIR,
) -> Article:
    result = build_crew(topic, verbose=verbose, config_dir=config_dir).kickoff(
        inputs={"topic": topic.strip()}
    )
    if not isinstance(result.pydantic, Article):
        raise InvalidArticleError("The final task did not return a validated Article.")
    return result.pydantic


def run(topic: str, *, verbose: bool = False, config_dir: Path = DEFAULT_CONFIG_DIR) -> str:
    """Compatibility wrapper returning Markdown text."""
    return run_article(topic, verbose=verbose, config_dir=config_dir).to_markdown()
