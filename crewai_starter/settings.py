"""Operator-owned model gateway; callers cannot select providers or credentials."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from dotenv import load_dotenv

DEFAULT_MODEL = "openai/gpt-oss-120b"


class ConfigurationError(ValueError):
    """A missing or invalid application setting."""


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    model: str = DEFAULT_MODEL
    provider: str = "groq"

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)
        provider = os.getenv("STARTER_LLM_PROVIDER","groq").strip()
        from .governance.policy import enabled
        if provider not in {"groq","openai"} or (provider != "groq" and enabled()):
            raise ConfigurationError("Model provider is not allowed in this deployment.")
        prefix = provider.upper()
        key = os.getenv(prefix+"_API_KEY","").strip()
        if not key or key in {"your_api_key_here","your_openai_key_here"}:
            raise ConfigurationError(f"Set {prefix}_API_KEY in your environment or local .env.")
        model = os.getenv(prefix+"_MODEL",DEFAULT_MODEL if provider=="groq" else "").strip()
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,128}",model) or model.startswith(provider+"/"):
            raise ConfigurationError(f"Set {prefix}_MODEL to an unprefixed model ID.")
        return cls(api_key=key,model=model,provider=provider)

    @property
    def route(self):
        return f"{self.provider}/{self.model}"


def build_llm(settings: Settings, *, temperature: float, timeout: int):
    """Create CrewAI's native LLM with explicit operator-selected provider."""
    from .governance.policy import enabled
    from .saas.limits import require_metered_model
    require_metered_model()
    from crewai import LLM
    if settings.provider not in {"groq","openai"} or (settings.provider!="groq" and enabled()):
        raise ConfigurationError("Model provider is not allowed in this deployment.")
    return LLM(model=settings.route,api_key=settings.api_key,temperature=temperature,timeout=timeout)
