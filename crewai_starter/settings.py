"""Operator-owned model gateway; callers cannot select providers or credentials."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from hashlib import sha256
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit
from dotenv import load_dotenv

DEFAULT_MODEL = "openai/gpt-oss-120b"


class ConfigurationError(ValueError):
    """A missing or invalid application setting."""


def ollama_endpoint(value: str) -> str:
    """Restrict the operator-owned endpoint to local/private infrastructure."""
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (parsed.scheme not in {"http", "https"} or not host or
                parsed.username is not None or parsed.password is not None or
                parsed.path not in {"", "/"} or parsed.query or parsed.fragment or
                not parsed.port or not 1 <= parsed.port <= 65535 or
                any(c.isspace() for c in value)):
            raise ValueError
        if host not in {"localhost", "127.0.0.1", "::1", "ollama", "host.docker.internal"}:
            addr = ip_address(host)
            if not any(addr in ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
                raise ValueError
        return f"{parsed.scheme}://{parsed.netloc.lower()}"
    except (ValueError, TypeError):
        raise ConfigurationError("Invalid private Ollama endpoint.") from None


def _allowed(provider):
    from .governance.policy import enabled
    return provider in {"groq", "openai", "ollama"} and (provider != "openai" or not enabled())


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    model: str = DEFAULT_MODEL
    provider: str = "groq"
    base_url: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)
        provider = os.getenv("STARTER_LLM_PROVIDER","groq").strip()
        if not _allowed(provider):
            raise ConfigurationError("Model provider is not allowed in this deployment.")
        if provider == "ollama":
            model = os.getenv("OLLAMA_MODEL", "").strip()
            if not re.fullmatch(r"[A-Za-z0-9._/-]+(?::[A-Za-z0-9._-]+)?", model) or len(model) > 128 or model.startswith(("ollama/", "ollama_chat/")) or "cloud" in model.lower().split(":")[-1].split("-"):
                raise ConfigurationError("Set OLLAMA_MODEL to an unprefixed local model ID.")
            return cls("ollama", model, provider, ollama_endpoint(os.getenv("STARTER_OLLAMA_URL", "http://127.0.0.1:11434")))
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
        return f"{'ollama_chat' if self.provider == 'ollama' else self.provider}/{self.model}"

    @property
    def admission_route(self):
        from .llmops.budget import profile_for
        return self.route_for_profile(profile_for(self))

    def route_for_profile(self, profile):
        route = self.route
        if self.provider == "ollama":
            route += "@" + sha256(ollama_endpoint(self.base_url or "").encode()).hexdigest()
        return route + ("#"+profile.fingerprint if profile else "")


def build_llm(settings: Settings, *, temperature: float, timeout: int):
    """Create CrewAI's native LLM with explicit operator-selected provider."""
    from .saas.limits import require_metered_model
    require_metered_model()
    from .llmops.budget import check_model
    check_model(settings)
    from crewai import LLM
    if not _allowed(settings.provider):
        raise ConfigurationError("Model provider is not allowed in this deployment.")
    kwargs = {}
    if settings.provider == "ollama":
        kwargs["base_url"] = ollama_endpoint(settings.base_url or "")
    elif settings.base_url is not None:
        raise ConfigurationError("Custom endpoints are not permitted for this provider.")
    return LLM(model=settings.route,api_key=settings.api_key,temperature=temperature,timeout=timeout,**kwargs)
