"""Command-line interface for Markdown or structured JSON output."""
import argparse
import sys
from pathlib import Path

from .configuration import DEFAULT_CONFIG_DIR
from .flow import FlowExecutionError, run_article_flow
from .settings import ConfigurationError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default="AI in finance")
    parser.add_argument("--output", type=Path, default=Path("my-blog.md"))
    parser.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG_DIR)
    parser.add_argument("--max-attempts", type=int, choices=range(1, 4), default=2,
                        help="Maximum crew attempts for invalid outputs (1-3).")
    parser.add_argument("--require-sources", action="store_true",
                        help="Reject articles with no reported sources.")
    parser.add_argument("--use-knowledge", action="store_true", help="Retrieve local knowledge; disable public web search.")
    parser.add_argument("--verbose", action="store_true", help="Enable detailed agent output.")
    args = parser.parse_args(argv)
    if not args.topic.strip():
        parser.error("--topic must not be empty")
    extension = args.output.suffix.lower()
    if extension not in {".md", ".json"}:
        parser.error("--output must be a Markdown (.md) or JSON (.json) file")
    if args.output.exists():
        parser.error("--output already exists; choose a different file name")
    try:
        article = run_article_flow(
            args.topic.strip(), verbose=args.verbose, config_dir=args.config_dir,
            max_attempts=args.max_attempts, require_sources=args.require_sources,
            **({"use_knowledge": True} if args.use_knowledge else {}),
        )
        content = article.model_dump_json(indent=2) + "\n" if extension == ".json" else article.to_markdown()
        with args.output.open("x", encoding="utf-8") as output:
            output.write(content)
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except FlowExecutionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print("Execution failed. Check dependencies, model access, API key, network and output format.", file=sys.stderr)
        return 1
    print(f"Article saved to {args.output}")
    return 0
