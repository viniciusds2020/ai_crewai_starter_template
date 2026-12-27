"""Native CrewAI Flow for bounded, observable article generation."""
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .configuration import DEFAULT_CONFIG_DIR
from .crew import InvalidArticleError, run_article
from .schemas import Article
from .retrieval import RetrievalContext, prepare_context
from .memory import MemoryNote
from .knowledge import verified_citations
from .chunking import Strategy
from .routing import ProfileSelector
from .settings import ConfigurationError
from .workforce.catalog import Specialty
from .agent_studio.contracts import AgentSpec
from .observability import observe, traced_flow

# Set privacy defaults before importing the CrewAI runtime.
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

from crewai.flow.flow import Flow, listen, or_, router, start

FailureCode = Literal["invalid_article", "missing_sources", "configuration", "execution"]


class ArticleFlowState(BaseModel):
    """In-memory execution state. Credentials and raw provider errors are not stored."""
    model_config = ConfigDict(validate_assignment=True)
    topic: str = ""
    config_dir: Path = DEFAULT_CONFIG_DIR
    verbose: bool = False
    specialty: Specialty | None = None
    custom_agent: AgentSpec | None = None
    max_attempts: int = Field(default=2, ge=1, le=3)
    require_sources: bool = False
    retrieval: RetrievalContext | None = None
    attempts: int = Field(default=0, ge=0)
    status: Literal["pending", "running", "retrying", "succeeded", "failed"] = "pending"
    article: Article | None = None
    failure_code: FailureCode | None = None


class FlowExecutionError(RuntimeError):
    """A terminal, sanitized flow failure."""

    def __init__(self, code: FailureCode, attempts: int):
        self.code = code
        self.attempts = attempts
        super().__init__(f"Article flow failed ({code}) after {attempts} attempt(s).")


class ArticleFlow(Flow[ArticleFlowState]):
    """Orchestrate the YAML-driven crew using deterministic routing and typed state."""

    @start()
    def initialize(self):
        self.state.status = "running"
        self.state.attempts = 0
        self.state.failure_code = None
        self.state.article = None

    @listen(or_(initialize, "retry"))
    def generate(self):
        self.state.status = "running"
        self.state.attempts += 1
        self.state.article = None
        self.state.failure_code = None
        try:
            kwargs = {"verbose": self.state.verbose, "config_dir": self.state.config_dir}
            if self.state.specialty is not None:
                kwargs["specialty"] = self.state.specialty
            if self.state.custom_agent is not None:
                kwargs["custom_agent"] = self.state.custom_agent
            if self.state.retrieval is not None:
                kwargs["retrieval"] = self.state.retrieval
            with observe("crew-attempt", **{"starter.attempt": self.state.attempts, "langfuse.observation.type": "chain"}) as metrics:
                candidate = run_article(self.state.topic, **kwargs)
                metrics["starter.output_valid"] = isinstance(candidate, Article)
            if not isinstance(candidate, Article):
                raise InvalidArticleError("Expected Article output.")
            # Revalidate in case a model was mutated after construction.
            article = Article.model_validate(candidate.model_dump())
            allowed = {(hit.document, hit.chunk_id) for hit in self.state.retrieval.knowledge} if self.state.retrieval else set()
            if any((ref.document, ref.chunk_id) not in allowed for ref in article.knowledge_sources):
                raise InvalidArticleError("Unretrieved local citation.")
            article.knowledge_sources = verified_citations(article.knowledge_sources,
                                                            self.state.retrieval.knowledge if self.state.retrieval else [])
        except ConfigurationError:
            self.state.failure_code = "configuration"
            return
        except (InvalidArticleError, ValidationError):
            self.state.failure_code = "invalid_article"
            return
        except Exception:
            self.state.failure_code = "execution"
            return

        private = bool(self.state.retrieval and self.state.retrieval.restricted)
        has_sources = bool(article.knowledge_sources or (article.sources and not private))
        report = self.state.retrieval.agentic_report if self.state.retrieval else None
        if report:
            from .agentic.retriever import cited_coverage
            if not cited_coverage(report, article.knowledge_sources, self.state.retrieval.knowledge):
                self.state.failure_code = "missing_sources"
                return
        if self.state.require_sources and not has_sources:
            self.state.failure_code = "missing_sources"
            return
        self.state.article = article

    @router(generate)
    def decide(self) -> Literal["accepted", "retry", "rejected"]:
        if self.state.article is not None:
            return "accepted"
        if (
            self.state.failure_code in {"invalid_article", "missing_sources"}
            and self.state.attempts < self.state.max_attempts
        ):
            self.state.status = "retrying"
            return "retry"
        return "rejected"

    @listen("accepted")
    def complete(self) -> Article:
        article = self.state.article
        if article is None:
            raise RuntimeError("Accepted route without an article.")
        self.state.status = "succeeded"
        return article

    @listen("rejected")
    def fail(self):
        self.state.status = "failed"


@traced_flow
def run_article_flow(
    topic: str, *, verbose: bool = False, config_dir: Path = DEFAULT_CONFIG_DIR,
    max_attempts: int = 2, require_sources: bool = False,
    use_knowledge: bool = False, memory_notes: list[MemoryNote] | None = None,
    knowledge_profile: ProfileSelector | None = None, knowledge_strategy: Strategy = "search",
    specialty: Specialty | None = None, custom_agent: AgentSpec | None = None,
) -> Article:
    """Run a fresh flow; only a successfully validated article may be exported."""
    from .governance.policy import assert_action, screen_model, GovernanceError
    access = assert_action("generate")
    from .saas.limits import require_metered_model
    require_metered_model()
    if access:
        if not use_knowledge or memory_notes is not None or verbose:
            raise GovernanceError(403, "Governed generation requires knowledge mode, without memory or verbose logging.")
        screen_model(topic)
    if custom_agent is not None:
        if not access or not use_knowledge or not require_sources or memory_notes is not None or config_dir!=DEFAULT_CONFIG_DIR:
            raise ConfigurationError('Custom agents require governed sourced knowledge.')
        screen_model(custom_agent.model_dump_json(),*custom_agent.model_dump().values())
    if specialty is not None and (not use_knowledge or not require_sources or memory_notes is not None or config_dir!=DEFAULT_CONFIG_DIR):
        raise ConfigurationError("Specialist drafts require trusted sourced knowledge without memory.")
    if not use_knowledge and (knowledge_profile is not None or knowledge_strategy != "search"):
        raise ConfigurationError("Knowledge options require use_knowledge.")
    if knowledge_strategy == "agentic" and memory_notes is not None:
        raise ConfigurationError("Agentic generation does not accept session memory.")
    if not topic.strip():
        raise ConfigurationError("Topic must not be empty.")
    try:
        state = ArticleFlowState(
            topic=topic.strip(), config_dir=config_dir, verbose=verbose, specialty=specialty,
            max_attempts=max_attempts, require_sources=require_sources,custom_agent=custom_agent,
        )
    except ValidationError:
        raise ConfigurationError("Max attempts must be between 1 and 3.") from None

    if use_knowledge or memory_notes is not None:
        with observe("retrieve-context", **{"langfuse.observation.type": "retriever"}) as metrics:
            state.retrieval = prepare_context(topic.strip(), use_knowledge=use_knowledge, memory_notes=memory_notes,
                                              knowledge_profile=knowledge_profile, knowledge_strategy=knowledge_strategy)
            metrics["starter.knowledge_hits"] = len(state.retrieval.knowledge)
            metrics["starter.memory_notes"] = len(state.retrieval.memory)
            if state.retrieval.route:
                metrics["starter.route_method"] = state.retrieval.route.method
                metrics["starter.route_profile"] = state.retrieval.route.profile or "all"
                metrics["starter.route_strategy"] = state.retrieval.route.strategy
    if state.retrieval and state.retrieval.agentic_report:
        if state.retrieval.agentic_report.status != "covered":
            raise FlowExecutionError("missing_sources", 0)
        # Agentic generation always needs at least one verified citation.
        state.require_sources = True
    if access and state.retrieval:
        screen_model(state.retrieval.knowledge_json(), *(h.excerpt for h in state.retrieval.knowledge))
    flow = ArticleFlow(initial_state=state, tracing=False, suppress_flow_events=True)
    flow.kickoff()
    final = flow.state
    if final.status == "succeeded" and final.article is not None:
        return final.article
    if final.failure_code == "configuration":
        raise ConfigurationError("Check your local Groq settings and YAML configuration.")
    raise FlowExecutionError(final.failure_code or "execution", final.attempts)
