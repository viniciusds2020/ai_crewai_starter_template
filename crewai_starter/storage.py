"""Explicit operator-owned state location; never accept paths from requests."""
import os
from pathlib import Path
from dotenv import load_dotenv


def state_directory() -> Path | None:
    load_dotenv(Path.cwd() / ".env", override=False)
    value = os.getenv("STARTER_STATE_DIR", "").strip()
    if not value:
        return None
    path = Path(value).expanduser().resolve()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path
