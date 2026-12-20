"""Small reproducible multi-hop benchmark; not a real-world quality estimate."""
import json
import os
from pathlib import Path
from unittest.mock import patch
from ..knowledge import retrieve_knowledge

CASES = [
    ("Checkout", {"enterprise/02_billing.md", "enterprise/03_ledger.md"}),
    ("Billing", {"enterprise/01_service.md", "enterprise/03_ledger.md"}),
    ("Financial data retention", {"enterprise/02_billing.md", "enterprise/03_ledger.md"}),
]

def evaluate():
    directory = Path(__file__).resolve().parents[2] / "examples" / "graph"
    totals = {"search":[], "graph":[]}
    with patch.dict(os.environ, {
        "STARTER_ENTERPRISE_SNAPSHOT":"", "STARTER_MULTIMODAL_SNAPSHOT":"", "STARTER_RETRIEVAL_MODE":"bm25",
        "STARTER_STATE_DIR":"", "STARTER_ROUTER_MODE":"rules",
        "STARTER_CHUNKING_MODE":"fixed", "STARTER_PARENT_CHILD":"false",
        "STARTER_RERANK_MODE":"none",
    }):
        for topic, relevant in CASES:
            for strategy in totals:
                hits = retrieve_knowledge(topic, directory, profile="enterprise", strategy=strategy, limit=4)
                totals[strategy].append(len(relevant & {h.document for h in hits}) / len(relevant))
        abstains = not retrieve_knowledge("unfindabletoken", directory, profile="enterprise", strategy="graph")
    return {"synthetic_queries":len(CASES), "baseline_recall_at_4":sum(totals["search"])/len(CASES),
            "graph_recall_at_4":sum(totals["graph"])/len(CASES), "no_match_abstention":abstains}

def main():
    result = evaluate()
    print(json.dumps(result, indent=2))
    return int(result["graph_recall_at_4"] != 1 or not result["no_match_abstention"])

if __name__ == "__main__":
    raise SystemExit(main())
