"""Command-line interface for Markdown or structured JSON output."""
import argparse
import sys
from pathlib import Path

from .configuration import DEFAULT_CONFIG_DIR
from .crew import run_article
from .settings import ConfigurationError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default="AI in finance")
    parser.add_argument("--output", type=Path, default=Path("my-blog.md"))
    parser.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG_DIR)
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
        article = run_article(args.topic.strip(), verbose=args.verbose, config_dir=args.config_dir)
        content = article.model_dump_json(indent=2) + "\n" if extension == ".json" else article.to_markdown()
        with args.output.open("x", encoding="utf-8") as output:
            output.write(content)
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception:
        print("Execution failed. Check dependencies, model access, API key, network and output format.", file=sys.stderr)
        return 1
    print(f"Article saved to {args.output}")
    return 0
