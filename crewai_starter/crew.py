"""Compose native CrewAI agents and tasks using validated YAML definitions."""
import os
from pathlib import Path

from .configuration import DEFAULT_CONFIG_DIR, load_definition
from .schemas import Article, ResearchReport
from .retrieval import RetrievalContext
from .knowledge import verified_citations
from .settings import ConfigurationError, Settings, build_llm
from .tools import build_tools
from .observability import observe, record_usage
from .llmops.budget import tracked_kickoff
from .workforce.catalog import Specialty, definition_for

OUTPUTS = {"text": None, "research_report": ResearchReport, "article": Article}


class InvalidArticleError(RuntimeError):
    """The crew finished without a validated article."""


def build_crew(
    topic: str, settings: Settings | None = None, *,
    verbose: bool = False, config_dir: Path = DEFAULT_CONFIG_DIR,
    private_mode: bool = False, specialty: Specialty | None = None, custom_agent=None,
):
    if not topic.strip():
        raise ConfigurationError("Topic must not be empty.")
    if specialty is not None and config_dir!=DEFAULT_CONFIG_DIR:
        raise ConfigurationError("Specialists use trusted default configuration.")
    definition = load_definition(config_dir)
    if specialty is not None:
        definition = definition_for(definition,specialty)
        private_mode = True
    if custom_agent is not None:
        if config_dir!=DEFAULT_CONFIG_DIR:
            raise ConfigurationError('Custom agents require trusted configuration.')
        from .agent_studio.customize import apply_spec
        definition=apply_spec(definition,custom_agent)
        private_mode=True
    settings = settings or Settings.from_env()

    os.environ.setdefault("OTEL_SDK_DISABLED", "true")
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from crewai import Agent, Crew, Process, Task

    llm = build_llm(settings, temperature=0.3, timeout=60)
    registry = build_tools()
    agents = {
        name: Agent(
            role=spec.role, goal=spec.goal, backstory=spec.backstory,
            tools=[registry[key] for key in spec.tools if not private_mode], llm=llm,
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
        process=Process.sequential, verbose=verbose, share_crew=False, memory=False,
    )


def run_article(
    topic: str, *, verbose: bool = False, config_dir: Path = DEFAULT_CONFIG_DIR,
    retrieval: RetrievalContext | None = None, specialty: Specialty | None = None, custom_agent=None,
) -> Article:
    context = retrieval or RetrievalContext()
    with observe("crew-kickoff", **{"langfuse.observation.type": "chain"}) as metrics:
        options = {"specialty":specialty} if specialty is not None else {}
        if custom_agent is not None:
            options["custom_agent"]=custom_agent
        result = tracked_kickoff(build_crew(
            topic, verbose=verbose, config_dir=config_dir, private_mode=context.restricted, **options,
        ), inputs={
            "topic": topic.strip(),
            "context_mode": ("local context only; web tools disabled; overview sampling, partial coverage"
                             if context.strategy == "overview" else
                             "local context only; web tools disabled; extractive section summary, bounded coverage"
                             if context.strategy == "summary" else
                             "local only; agentic evidence passed lexical coverage, not factual verification; cite original evidence for every facet and acknowledge uncertainty"
                             if context.strategy == "agentic" else
                             "local context only; web tools disabled" if context.restricted else "public web"),
            "knowledge_context": context.knowledge_json(),
            "memory_context": context.memory_json(),
        })
        record_usage(metrics, getattr(result, "token_usage", None))
    if not isinstance(result.pydantic, Article):
        raise InvalidArticleError("The final task did not return a validated Article.")
    # Citation integrity is deterministic: every local ID must belong to retrieved evidence.
    allowed = {(hit.document, hit.chunk_id) for hit in context.knowledge}
    if any((ref.document, ref.chunk_id) not in allowed for ref in result.pydantic.knowledge_sources):
        raise InvalidArticleError("The article cited a local chunk that was not retrieved.")
    return result.pydantic.model_copy(update={"knowledge_sources": verified_citations(
        result.pydantic.knowledge_sources, context.knowledge)})


def run(topic: str, *, verbose: bool = False, config_dir: Path = DEFAULT_CONFIG_DIR) -> str:
    """Compatibility wrapper returning Markdown text."""
    return run_article(topic, verbose=verbose, config_dir=config_dir).to_markdown()
