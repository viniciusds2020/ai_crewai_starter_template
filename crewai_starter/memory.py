"""Opt-in, bounded, session session memory; no automatic cross-session sharing."""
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




class PersistentMemoryStore(MemoryStore):
    """SQLite transactions serialize session lifecycle across local processes."""
    def __init__(self, path, *, ttl_seconds=3600, capacity=64):
        super().__init__(ttl_seconds=ttl_seconds, capacity=capacity)
        self.path = path

    def _transaction(self):
        from contextlib import contextmanager
        import sqlite3
        from time import time

        @contextmanager
        def transaction():
            db = sqlite3.connect(self.path, timeout=10)
            try:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS sessions (key TEXT PRIMARY KEY, expires REAL)")
                db.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, key TEXT REFERENCES sessions(key) ON DELETE CASCADE, note TEXT)")
                db.execute("DELETE FROM sessions WHERE expires <= ?", (time(),))
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
        return transaction()

    def create(self):
        from time import time
        token = token_urlsafe(32)
        with self._transaction() as db:
            if db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] >= self.capacity:
                raise MemoryCapacityError("Memory session capacity reached.")
            db.execute("INSERT INTO sessions VALUES (?, ?)", (self._key(token), time() + self.ttl_seconds))
        return MemorySession(memory_session=token, expires_in_seconds=self.ttl_seconds)

    def read(self, token):
        key = self._key(token)
        with self._transaction() as db:
            exists = db.execute("SELECT 1 FROM sessions WHERE key=?", (key,)).fetchone()
            rows = db.execute("SELECT note FROM notes WHERE key=? ORDER BY id", (key,)).fetchall()
        if not exists:
            raise MemorySessionError("Unknown or expired memory session.")
        return [MemoryNote.model_validate_json(row[0]) for row in rows]

    def remember(self, token, topic, title, content):
        key = self._key(token)
        with self._transaction() as db:
            if not db.execute("SELECT 1 FROM sessions WHERE key=?", (key,)).fetchone():
                return False
            note = MemoryNote(topic=topic[:500], title=title[:200], excerpt=content[:500])
            db.execute("INSERT INTO notes(key, note) VALUES (?, ?)", (key, note.model_dump_json()))
            db.execute("DELETE FROM notes WHERE key=? AND id NOT IN (SELECT id FROM notes WHERE key=? ORDER BY id DESC LIMIT 5)", (key, key))
        return True

    def forget(self, token):
        with self._transaction() as db:
            return db.execute("DELETE FROM sessions WHERE key=?", (self._key(token),)).rowcount > 0


class ConfiguredMemoryStore:
    """Resolve persistence lazily, after .env loading; ephemeral by default."""
    def __init__(self):
        self.local = MemoryStore()

    def _store(self):
        from .governance.policy import assert_action
        assert_action("memory")
        from .storage import state_directory
        directory = state_directory()
        return PersistentMemoryStore(directory / "sessions.sqlite3") if directory else self.local

    def create(self):
        return self._store().create()

    def read(self, token):
        return self._store().read(token)

    def remember(self, token, topic, title, content):
        return self._store().remember(token, topic, title, content)

    def forget(self, token):
        return self._store().forget(token)


memory_store = ConfiguredMemoryStore()
