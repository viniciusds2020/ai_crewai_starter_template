"""Run a bounded JSON automation locally; no writes or model calls."""
import argparse
import sys
from pathlib import Path
from pydantic import ValidationError
from .contracts import AutomationRequest
from .service import run_automation, AutomationError
from ..governance.policy import cli_authorize, GovernanceError

MAX_BYTES = 128 * 1024


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        with cli_authorize("automation"):
            with args.input.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("Input exceeds limit.")
            result = run_automation(AutomationRequest.model_validate_json(raw))
        print(result.model_dump_json(indent=2))
        return 0
    except (OSError, ValueError, ValidationError, GovernanceError, AutomationError):
        print("Automation failed; check input, authorization and runtime.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
