"""Document-level ranking metrics and explicit lexical replay checks."""
from math import log2, ceil
from statistics import mean
from ..knowledge import tokens
from ..routing import normalize


def ranking(documents, labels, k):
    """Duplicates consume rank slots but cannot earn credit twice; short lists pad precision."""
    seen = set()
    gains = []
    for document in documents[:k]:
        gains.append(labels.get(document, 0) if document not in seen else 0)
        seen.add(document)
    relevant = sum(g > 0 for g in gains)
    dcg = lambda grades: sum((2**g-1)/log2(i+2) for i,g in enumerate(grades))
    ideal = dcg(sorted(labels.values(), reverse=True)[:k])
    return {"precision_at_k": relevant/k, "recall_at_k": relevant/len(labels),
            "mrr_at_k": next((1/(i+1) for i,g in enumerate(gains) if g),0.0),
            "ndcg_at_k": dcg(gains)/ideal}


def contains(text, phrase):
    # Token-boundary, accent-insensitive matching; not claim entailment.
    haystack = " ".join(tokens(normalize(text)))
    needle = " ".join(tokens(normalize(phrase)))
    return bool(needle and f" {needle} " in f" {haystack} ")


def replay(case, answer, hits):
    expected_abstain = case.expected_status in {"no_evidence", "partial"}
    allowed = {(h.document,h.chunk_id) for h in hits}
    refs = {(r.document,r.chunk_id) for r in answer.citations}
    valid = len(refs & allowed) / len(refs) if refs else (None if expected_abstain else 0.0)
    phrase_score = support = None
    forbidden = sum(contains(answer.answer, p) for p in case.forbidden_phrases)
    if not expected_abstain:
        phrase_score = sum(contains(answer.answer,p) for p in case.required_phrases)/len(case.required_phrases)
        evidence_terms = set(tokens(normalize(" ".join(h.excerpt for h in hits if (h.document,h.chunk_id) in refs))))
        support = sum(set(tokens(normalize(p))) <= evidence_terms for p in case.required_phrases)/len(case.required_phrases)
    passed = (answer.abstained if expected_abstain else
              not answer.abstained and phrase_score == 1 and valid == 1 and bool(refs)
              and support == 1 and any(d in case.relevant_documents for d,_ in refs))
    return {"expected_abstention": expected_abstain, "abstained": answer.abstained,
            "phrase_coverage": phrase_score, "evidence_phrase_support": support, "citation_integrity": valid,
            "forbidden_phrase_matches": forbidden, "passed": bool(passed and not forbidden)}


def average(values):
    present = [v for v in values if v is not None]
    return mean(present) if present else None


def percentile(values, p):
    return sorted(values)[ceil(p*len(values))-1] if values else None
