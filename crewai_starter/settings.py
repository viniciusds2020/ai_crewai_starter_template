"""Runtime configuration independent of agent and task definitions."""
from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_MODEL = "openai/gpt-oss-120b"


class ConfigurationError(ValueError):
    """A missing or invalid application setting."""


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    model: str = DEFAULT_MODEL

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)
        key = os.getenv("GROQ_API_KEY", "").strip()
        if not key or key == "your_api_key_here":
            raise ConfigurationError("Set GROQ_API_KEY in your environment or local .env.")
        model = os.getenv("GROQ_MODEL", DEFAULT_MODEL).strip()
        if not model or model.startswith("groq/"):
            raise ConfigurationError("GROQ_MODEL must be a Groq model ID, without the groq/ prefix.")
        return cls(api_key=key, model=model)
