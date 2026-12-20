"""Small synthetic balanced-query regression; not an estimate of semantic accuracy."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from .retriever import retrieve_agentic
from ..knowledge import retrieve_knowledge

CASES = [
    ("retention policy and recovery RPO", {"retention.md", "recovery.md"}),
    ("recovery RPO; latency threshold", {"recovery.md", "latency.md"}),
    ("retention policy and latency threshold", {"retention.md", "latency.md"}),
]


def evaluate():
    root = Path(__file__).resolve().parents[2] / "examples" / "agentic"
    baseline, agentic, full = [], [], []
    with patch.dict(os.environ, {"STARTER_GOVERNANCE_MODE":"local", "STARTER_AGENTIC_PLANNER":"rules",
                                "STARTER_RETRIEVAL_MODE":"bm25", "STARTER_STATE_DIR":"",
                                "STARTER_ENTERPRISE_SNAPSHOT":"", "STARTER_MULTIMODAL_SNAPSHOT":"",
                                "STARTER_CHUNKING_MODE":"fixed", "STARTER_PARENT_CHILD":"false",
                                "STARTER_RERANK_MODE":"none"}):
        for question, relevant in CASES:
            hits = retrieve_knowledge(question, root, limit=2)
            result = retrieve_agentic(question, root, limit=2)
            baseline.append(len(relevant & {h.document for h in hits}) / len(relevant))
            agentic.append(len(relevant & {h.document for h in result.hits}) / len(relevant))
            full.append(result.report.status == "covered")
        gap = retrieve_agentic("retention policy and unobtainium", root, limit=2)
        none = retrieve_agentic("unobtainium", root)
    return {"synthetic_queries":len(CASES), "baseline_recall_at_2":sum(baseline)/len(CASES),
            "agentic_recall_at_2":sum(agentic)/len(CASES), "full_coverage_rate":sum(full)/len(CASES),
            "partial_gap_detected":gap.report.status == "partial", "no_match_abstention":none.report.status == "no_evidence"}


def main():
    result = evaluate()
    print(json.dumps(result, indent=2))
    return int(result["agentic_recall_at_2"] != 1 or result["full_coverage_rate"] != 1
               or not result["partial_gap_detected"] or not result["no_match_abstention"])


if __name__ == "__main__":
    raise SystemExit(main())
