"""Credential-free, deterministic retrieval regression benchmark (not LLM quality)."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from .knowledge import retrieve_knowledge

CASES = [
    ("CrewAI workflows", "agents.md"),
    ("vector search embeddings", "retrieval.md"),
    ("tomato irrigation", "garden.md"),
    ("nonexistentword", None),
]


def evaluate():
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        for filename, content in {
            "agents.md": "CrewAI orchestrates agents and workflows.",
            "retrieval.md": "Vector search uses embeddings and similarity.",
            "garden.md": "Tomato irrigation waters plants.",
        }.items():
            (directory / filename).write_text(content, encoding="utf-8")
        ranks = []
        abstentions = []
        with patch.dict(os.environ, {"STARTER_RETRIEVAL_MODE": "lexical", "STARTER_STATE_DIR": "", "STARTER_ENTERPRISE_SNAPSHOT": "", "STARTER_MULTIMODAL_SNAPSHOT": "",
                                     "STARTER_CHUNKING_MODE": "fixed", "STARTER_PARENT_CHILD": "false",
                                     "STARTER_RERANK_MODE": "none", "STARTER_ROUTER_MODE": "rules",
                                     "STARTER_SEMANTIC_THRESHOLD": "0.55"}):
            for query, expected in CASES:
                hits = retrieve_knowledge(query, directory)
                if expected is None:
                    abstentions.append(not hits)
                    continue
                rank = next((i for i, hit in enumerate(hits, 1) if hit.document == expected), None)
                ranks.append(rank)
    return {"queries": len(CASES), "recall_at_4": sum(r is not None for r in ranks) / len(ranks),
            "mrr_at_4": sum(1 / r if r else 0 for r in ranks) / len(ranks),
            "abstention_accuracy": sum(abstentions) / len(abstentions)}


def main():
    result = evaluate()
    print(json.dumps(result, indent=2))
    return int(any(result[k] < 1.0 for k in ("recall_at_4", "mrr_at_4", "abstention_accuracy")))


if __name__ == "__main__":
    raise SystemExit(main())
