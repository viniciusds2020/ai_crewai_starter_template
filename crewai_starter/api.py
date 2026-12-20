"""Authenticated local HTTP API for the CrewAI article-generation Flow."""
import os
from pathlib import Path
from secrets import compare_digest

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

from .schemas import Article
from .service import ArticleRequest, ServiceError, VERSION, generate_article

security = APIKeyHeader(name="X-API-Key", auto_error=False)
_STATUS = {
    "configuration": 503, "busy": 429,
    "invalid_article": 502, "missing_sources": 502, "execution": 502,
}


def create_app(api_key: str | None = None) -> FastAPI:
    """Create an API with a separate service key (never the Groq credential)."""
    if api_key is None:
        load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)
        api_key = os.getenv("STARTER_API_KEY", "")
    key = api_key.strip()

    app = FastAPI(title="CrewAI Starter Template API", version=VERSION)

    def require_key(provided: str | None = Depends(security)) -> None:
        if len(key) < 32 or key == "your_local_service_key_here":
            raise HTTPException(503, detail="Service API key is not configured.")
        if not provided or not compare_digest(provided.encode(), key.encode()):
            raise HTTPException(401, detail="Invalid or missing service API key.")

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, __: RequestValidationError):
        # Do not echo incoming request bodies or accidental credential fields.
        return JSONResponse(status_code=422, content={"detail": "Invalid article request."})

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        """Process liveness only; does not check Groq availability."""
        return {"status": "ok", "version": VERSION}

    @app.post(
        "/v1/articles", response_model=Article, tags=["articles"],
        dependencies=[Depends(require_key)],
        responses={401: {"description": "Missing or invalid service key"},
                   422: {"description": "Invalid request"},
                   429: {"description": "Generation already running"},
                   502: {"description": "Generation failed"},
                   503: {"description": "Service not configured"}},
    )
    def create_article(request: ArticleRequest) -> Article:
        try:
            return generate_article(request)
        except ServiceError as exc:
            headers = {"Retry-After": "5"} if exc.code == "busy" else None
            raise HTTPException(
                _STATUS[exc.code], detail={"code": exc.code, "message": str(exc)},
                headers=headers,
            ) from None

    return app


app = create_app()
