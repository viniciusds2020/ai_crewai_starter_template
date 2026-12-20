"""Atomic operator refresh and fail-closed, freshness-checked corpus loading."""
from collections import Counter
from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
import httpx
from .contracts import Snapshot, EnterpriseStatus, MAX_SNAPSHOT
from .connectors import read_config, fetch
from ..settings import ConfigurationError

def _path():
    value = os.getenv("STARTER_ENTERPRISE_SNAPSHOT", "").strip()
    return Path(value) if value else None

def _age_limit():
    try:
        value = int(os.getenv("STARTER_ENTERPRISE_MAX_AGE_SECONDS", "86400"))
        if not 60 <= value <= 2592000:
            raise ValueError
        return value
    except ValueError:
        raise ConfigurationError("Invalid enterprise snapshot freshness limit.") from None

def _read(path):
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_SNAPSHOT + 1)
        if len(raw) > MAX_SNAPSHOT:
            raise ValueError
        snapshot = Snapshot.model_validate_json(raw)
        if (datetime.now(timezone.utc) - snapshot.created_at).total_seconds() < -60:
            raise ValueError
        return snapshot
    except Exception:
        raise ConfigurationError("Enterprise snapshot unavailable or invalid; run operator sync.") from None

def _expired(snapshot):
    return (datetime.now(timezone.utc) - snapshot.created_at).total_seconds() > _age_limit()

def load_documents():
    path = _path()
    if path is None:
        return []
    snapshot = _read(path)
    if _expired(snapshot):
        raise ConfigurationError("Enterprise snapshot expired; run operator sync.")
    return snapshot.documents

def status():
    from ..governance.policy import assert_action
    assert_action("status_global","ingest")
    path = _path()
    if path is None:
        return EnterpriseStatus(state="disabled")
    try:
        snapshot = _read(path)
        return EnterpriseStatus(state="expired" if _expired(snapshot) else "ready",
                                created_at=snapshot.created_at, documents=len(snapshot.documents),
                                providers=dict(Counter(d.source.provider for d in snapshot.documents)))
    except ConfigurationError:
        return EnterpriseStatus(state="unavailable")

def sync(config_path: Path, output_path: Path, *, transport=None):
    from ..governance.policy import assert_action
    assert_action("ingest")
    config = read_config(config_path)
    documents = []
    # No shared cookies, auth or redirects across source boundaries.
    for source in config.sources:
        with httpx.Client(timeout=20, follow_redirects=False, trust_env=False, transport=transport) as client:
            for resource in source.resources:
                try:
                    client.cookies.clear()
                    documents.append(fetch(source, resource, config_path.parent, client))
                except Exception:
                    raise ConfigurationError(f"Enterprise fetch failed for approved alias {resource.alias}; snapshot unchanged.") from None
    snapshot = Snapshot(created_at=datetime.now(timezone.utc), documents=documents)
    data = snapshot.model_dump_json().encode()
    if len(data) > MAX_SNAPSHOT:
        raise ConfigurationError("Enterprise snapshot exceeds size limit; snapshot unchanged.")
    temp = None
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=output_path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, output_path)
    except OSError:
        raise ConfigurationError("Enterprise snapshot could not be published.") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return snapshot
