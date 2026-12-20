"""Shared application boundary for REST and MCP; no caller-controlled paths."""
from threading import BoundedSemaphore
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .schemas import Article
from .settings import ConfigurationError

VERSION = "1.3.0"
ErrorCode = Literal["configuration", "busy", "invalid_article", "missing_sources", "execution"]
_MESSAGES = {
    "configuration": "The service is not configured. Check server-side settings.",
    "busy": "The service is busy; try again later.",
    "invalid_article": "The crew did not produce a valid article.",
    "missing_sources": "The article did not meet the source-presence policy.",
    "execution": "Article generation failed.",
}
# CrewAI owns process-level resources. Limit concurrent generations per process.
_slots = BoundedSemaphore(1)


class ArticleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str = Field(min_length=1, max_length=500)
    max_attempts: int = Field(default=2, ge=1, le=3, strict=True)
    require_sources: bool = Field(default=False, strict=True)


class ServiceError(RuntimeError):
    def __init__(self, code: ErrorCode):
        self.code = code
        super().__init__(_MESSAGES[code])


def _run_flow(request: ArticleRequest) -> Article:
    # Lazy import avoids CrewAI initialization during health checks and MCP startup.
    from .flow import FlowExecutionError, run_article_flow

    try:
        return run_article_flow(
            request.topic, max_attempts=request.max_attempts,
            require_sources=request.require_sources,
        )
    except ConfigurationError:
        raise ServiceError("configuration") from None
    except FlowExecutionError as exc:
        raise ServiceError(exc.code) from None


def generate_article(request: ArticleRequest) -> Article:
    """Shared synchronous, bounded service; callers run it outside async event loops."""
    if not _slots.acquire(blocking=False):
        raise ServiceError("busy")
    try:
        try:
            result = _run_flow(request)
            if not isinstance(result, Article):
                raise ServiceError("invalid_article")
            return Article.model_validate(result.model_dump())
        except ServiceError:
            raise
        except ValidationError:
            raise ServiceError("invalid_article") from None
        except Exception:
            raise ServiceError("execution") from None
    finally:
        _slots.release()
