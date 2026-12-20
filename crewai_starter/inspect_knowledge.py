"""Inspect retrieval results without article generation; auto routing may call Groq if configured."""
import argparse
import json
from .chunking import PROFILES
from .knowledge import retrieve_knowledge
from .settings import ConfigurationError
from .routing import resolve_route
from .governance.policy import cli_authorize
from .agentic.retriever import retrieve_agentic


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--profile", choices=(*PROFILES, "auto"))
    parser.add_argument("--strategy", choices=["search", "overview", "summary", "graph", "agentic"], default="search")
    parser.add_argument("--limit", type=int, choices=range(1, 21), default=None)
    parser.add_argument("--show-route", action="store_true")
    args = parser.parse_args()
    try:
        with cli_authorize("knowledge"):
            route = resolve_route(args.topic, args.profile, args.strategy)
            limit = args.limit if args.limit is not None else (20 if route.strategy == "summary" else 4)
            if route.strategy != "summary" and limit > 5:
                parser.error("Non-summary strategies permit at most five hits.")
            agentic = retrieve_agentic(args.topic, limit=limit, profile=route.profile) if route.strategy == "agentic" else None
            results = agentic.hits if agentic else retrieve_knowledge(args.topic, limit=limit, profile=route.profile, strategy=route.strategy)
    except ConfigurationError as exc:
        parser.exit(2, str(exc) + "\n")
    hits = [hit.model_dump() for hit in results]
    output = {"route": route.model_dump(), "hits": hits} if args.show_route or agentic else hits
    if agentic:
        output["agentic_report"] = agentic.report.model_dump()
    print(json.dumps(output,
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
