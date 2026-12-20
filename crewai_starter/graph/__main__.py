"""Inspect a local graph neighborhood without API keys or LLM calls."""
import argparse
from ..chunking import PROFILES
from ..settings import ConfigurationError
from .service import GraphRequest, query_graph
from pydantic import ValidationError
from ..governance.policy import cli_authorize

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--profile", choices=PROFILES)
    parser.add_argument("--hops", type=int, default=2)
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    try:
        with cli_authorize("graph"):
            result = query_graph(GraphRequest.model_validate(vars(args)))
        print(result.model_dump_json(indent=2))
    except (ValidationError, ConfigurationError):
        parser.exit(2, "Invalid graph request or unavailable knowledge corpus.\n")

if __name__ == "__main__":
    main()
