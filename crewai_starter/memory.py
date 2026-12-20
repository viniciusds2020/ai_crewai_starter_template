"""Opt-in, bounded, process-local session memory; no automatic cross-session sharing."""
from collections import deque
from dataclasses import dataclass, field
from hashlib import sha256
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

SessionToken = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]


class MemoryNote(BaseModel):
    topic: str
    title: str
    excerpt: str


class MemorySession(BaseModel):
    memory_session: SessionToken = Field(repr=False)
    expires_in_seconds: int


class MemorySessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    memory_session: SessionToken = Field(repr=False)


class MemoryForgotten(BaseModel):
    forgotten: bool


class MemorySessionError(RuntimeError):
    pass


class MemoryCapacityError(RuntimeError):
    pass


@dataclass
class _Session:
    expires: float
    notes: deque[MemoryNote] = field(default_factory=lambda: deque(maxlen=5))


class MemoryStore:
    def __init__(self, *, ttl_seconds: int = 3600, capacity: int = 64):
        self.ttl_seconds = ttl_seconds
        self.capacity = capacity
        self._sessions: dict[str, _Session] = {}
        self._lock = Lock()

    @staticmethod
    def _key(token: str) -> str:
        return sha256(token.encode()).hexdigest()

    def _prune(self):
        now = monotonic()
        for key in [key for key, session in self._sessions.items() if session.expires <= now]:
            del self._sessions[key]

    def create(self) -> MemorySession:
        with self._lock:
            self._prune()
            if len(self._sessions) >= self.capacity:
                raise MemoryCapacityError("Memory session capacity reached.")
            token = token_urlsafe(32)
            self._sessions[self._key(token)] = _Session(expires=monotonic() + self.ttl_seconds)
        return MemorySession(memory_session=token, expires_in_seconds=self.ttl_seconds)

    def read(self, token: str) -> list[MemoryNote]:
        with self._lock:
            self._prune()
            session = self._sessions.get(self._key(token))
            if session is None:
                raise MemorySessionError("Unknown or expired memory session.")
            return [note.model_copy(deep=True) for note in session.notes]

    def remember(self, token: str, topic: str, title: str, content: str) -> bool:
        with self._lock:
            self._prune()
            session = self._sessions.get(self._key(token))
            if session is None:
                return False
            session.notes.append(MemoryNote(topic=topic[:500], title=title[:200], excerpt=content[:500]))
            return True

    def forget(self, token: str) -> bool:
        with self._lock:
            self._prune()
            return self._sessions.pop(self._key(token), None) is not None


memory_store = MemoryStore()
