"""Shared application boundary for REST and MCP; no caller-controlled paths."""
from threading import BoundedSemaphore
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .schemas import Article
from .settings import ConfigurationError
from .governance.policy import GovernanceError, assert_action
from .memory import MemorySessionError, SessionToken, memory_store
from .chunking import Strategy
from .routing import ProfileSelector

from .workforce.catalog import Specialty

VERSION = "5.2.0"
ErrorCode = Literal["forbidden", "configuration", "busy", "invalid_article", "missing_sources", "execution", "memory_session"]
_MESSAGES = {
    "forbidden": "Operation not permitted by governance policy.",
    "configuration": "The service is not configured. Check server-side settings.",
    "busy": "The service is busy; try again later.",
    "invalid_article": "The crew did not produce a valid article.",
    "missing_sources": "The article did not meet the source-presence policy.",
    "execution": "Article generation failed.",
    "memory_session": "Unknown or expired memory session.",
}
# CrewAI owns process-level resources. Limit concurrent generations per process.
_slots = BoundedSemaphore(1)


class ArticleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str = Field(min_length=1, max_length=500)
    max_attempts: int = Field(default=2, ge=1, le=3, strict=True)
    require_sources: bool = Field(default=False, strict=True)
    use_knowledge: bool = Field(default=False, strict=True)
    knowledge_profile: ProfileSelector | None = None
    knowledge_strategy: Strategy = "search"
    specialty: Specialty | None = None

    @model_validator(mode="after")
    def profile_requires_knowledge(self):
        if self.specialty is not None and (not self.use_knowledge or not self.require_sources or self.memory_session is not None):
            raise ValueError("Specialist drafts require sourced knowledge without memory.")
        if not self.use_knowledge and (self.knowledge_profile is not None or self.knowledge_strategy != "search"):
            raise ValueError("Knowledge options require use_knowledge.")
        if self.knowledge_strategy == "agentic" and self.memory_session is not None:
            raise ValueError("Agentic generation does not accept session memory.")
        return self

    memory_session: SessionToken | None = Field(default=None, repr=False)


class ServiceError(RuntimeError):
    def __init__(self, code: ErrorCode):
        self.code = code
        super().__init__(_MESSAGES[code])


def _run_flow(request: ArticleRequest, *, custom_agent=None) -> Article:
    # Lazy import avoids CrewAI initialization during health checks and MCP startup.
    from .flow import FlowExecutionError, run_article_flow

    try:
        kwargs = {'custom_agent':custom_agent} if custom_agent is not None else {}
        if request.use_knowledge:
            kwargs["use_knowledge"] = True
            if request.knowledge_profile is not None:
                kwargs["knowledge_profile"] = request.knowledge_profile
            if request.knowledge_strategy != "search":
                kwargs["knowledge_strategy"] = request.knowledge_strategy
        if request.specialty is not None:
            kwargs["specialty"] = request.specialty
        if request.memory_session is not None:
            kwargs["memory_notes"] = memory_store.read(request.memory_session)
        return run_article_flow(
            request.topic, max_attempts=request.max_attempts,
            require_sources=request.require_sources, **kwargs,
        )
    except GovernanceError:
        raise ServiceError("forbidden") from None
    except MemorySessionError:
        raise ServiceError("memory_session") from None
    except ConfigurationError:
        raise ServiceError("configuration") from None
    except FlowExecutionError as exc:
        raise ServiceError(exc.code) from None


def generate_article(request: ArticleRequest, *, custom_agent=None) -> Article:
    """Shared synchronous, bounded service; callers run it outside async event loops."""
    access = assert_action("generate")
    from .saas.limits import require_metered_model
    require_metered_model()
    if access and (not request.use_knowledge or request.memory_session is not None):
        raise ServiceError("forbidden")
    if not _slots.acquire(blocking=False):
        raise ServiceError("busy")
    try:
        try:
            result = _run_flow(request,custom_agent=custom_agent) if custom_agent is not None else _run_flow(request)
            if not isinstance(result, Article):
                raise ServiceError("invalid_article")
            validated = Article.model_validate(result.model_dump())
            if request.memory_session is not None:
                memory_store.remember(request.memory_session, request.topic, validated.title, validated.content)
            return validated
        except ServiceError:
            raise
        except ValidationError:
            raise ServiceError("invalid_article") from None
        except Exception:
            raise ServiceError("execution") from None
    finally:
        _slots.release()
