"""Inspect retrieval results locally without running a Crew or calling Groq."""
import argparse
import json
from .chunking import PROFILES
from .knowledge import retrieve_knowledge
from .settings import ConfigurationError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--profile", choices=PROFILES)
    parser.add_argument("--strategy", choices=["search", "overview", "summary"], default="search")
    parser.add_argument("--limit", type=int, choices=range(1, 21), default=None)
    args = parser.parse_args()
    limit = args.limit if args.limit is not None else (20 if args.strategy == "summary" else 4)
    if args.strategy != "summary" and limit > 5:
        parser.error("Search and overview permit at most five hits.")
    try:
        results = retrieve_knowledge(args.topic, limit=limit, profile=args.profile, strategy=args.strategy)
    except ConfigurationError as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps([hit.model_dump() for hit in results], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
