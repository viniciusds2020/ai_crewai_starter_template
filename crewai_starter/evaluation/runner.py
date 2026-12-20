"""Run a bounded benchmark in a separate trusted local process; no API endpoint."""
import hashlib
import os
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from .contracts import Dataset, Answers, Gates, Rates
from .metrics import ranking, replay, average, percentile
from .judges import sample, crewai_score, require_external
from ..governance.policy import enabled
from ..settings import ConfigurationError
from ..knowledge import retrieve_knowledge
from ..agentic.retriever import retrieve_agentic

# Fixed deterministic retrieval; don't use ambient external services or production snapshots.
ENV = {"STARTER_RETRIEVAL_MODE":"bm25","STARTER_AGENTIC_PLANNER":"rules","STARTER_ROUTER_MODE":"rules",
       "STARTER_CHUNKING_MODE":"fixed","STARTER_PARENT_CHILD":"false","STARTER_RERANK_MODE":"none",
       "STARTER_STATE_DIR":"","STARTER_ENTERPRISE_SNAPSHOT":"","STARTER_MULTIMODAL_SNAPSHOT":"",
       "STARTER_TELEMETRY":"false"}


def _digest(model):
    return hashlib.sha256(model.model_dump_json().encode()).hexdigest()


def _summary(rows):
    summary = {key:average([r["ranking"][key] for r in rows if r["ranking"]])
               for key in ("precision_at_k","recall_at_k","mrr_at_k","ndcg_at_k")}
    summary.update({"cases":len(rows),"positive_cases":sum(r["ranking"] is not None for r in rows),
                    "answerable_cases":sum(r["expected_status"] in {"hits","covered"} for r in rows),
                    "judged_cases":sum(r["judge"] is not None for r in rows),
                    "status_accuracy":average([r["status_correct"] for r in rows]),
                    "no_evidence_accuracy":average([r["status_correct"] for r in rows if r["expected_status"]=="no_evidence"]),
                    "retrieval_p50_ms":percentile([r["retrieval_ms"] for r in rows],.5),
                    "retrieval_p95_ms":percentile([r["retrieval_ms"] for r in rows],.95)})
    answers = [r["answer"] for r in rows if r["answer"] is not None]
    summary.update({"phrase_coverage":average([a["phrase_coverage"] for a in answers]),
                    "citation_integrity":average([a["citation_integrity"] for a in answers]),
                    "evidence_phrase_support":average([a["evidence_phrase_support"] for a in answers]),
                    "answer_pass_rate":average([a["passed"] for a in answers]),
                    "recorded_answer_p95_ms":percentile([a["latency_ms"] for a in answers if a["latency_ms"] is not None],.95),
                    "recorded_prompt_tokens":sum(a["prompt_tokens"] for a in answers) if answers and all(a["prompt_tokens"] is not None for a in answers) else None,
                    "recorded_completion_tokens":sum(a["completion_tokens"] for a in answers) if answers and all(a["completion_tokens"] is not None for a in answers) else None,
                    "recorded_cost_usd":sum(a["estimated_cost_usd"] for a in answers) if answers and all(a["estimated_cost_usd"] is not None for a in answers) else None})
    for key in ("faithfulness","answer_relevance","context_precision"):
        summary["judge_"+key] = average([r["judge"]["scores"][key] for r in rows if r["judge"]])
    return summary


def _failures(summary, gates, answers_required, scope):
    failures=[]
    def minimum(metric, threshold):
        value=summary[metric]
        if threshold is not None and (value is None or value < threshold):
            failures.append({"scope":scope,"metric":metric,"actual":value,"minimum":threshold})
    if summary["positive_cases"]:
        for metric, threshold in [("precision_at_k",gates.min_precision),("recall_at_k",gates.min_recall),
                                  ("mrr_at_k",gates.min_mrr),("ndcg_at_k",gates.min_ndcg)]:
            minimum(metric,threshold)
    minimum("status_accuracy",gates.min_status_accuracy)
    if answers_required:
        if summary["answerable_cases"]:
            minimum("phrase_coverage",gates.min_phrase_coverage)
            minimum("evidence_phrase_support",gates.min_evidence_phrase_support)
            minimum("citation_integrity",gates.min_citation_integrity)
        minimum("answer_pass_rate",gates.min_answer_pass_rate)
    if scope=="overall":
        for key,threshold in [("judge_faithfulness",gates.min_judge_faithfulness),
                              ("judge_answer_relevance",gates.min_judge_relevance),
                              ("judge_context_precision",gates.min_judge_context_precision)]:
            minimum(key,threshold)
        for key,threshold in [("retrieval_p95_ms",gates.max_p95_ms),("recorded_cost_usd",gates.max_recorded_cost_usd)]:
            if threshold is not None and (summary[key] is None or summary[key]>threshold):
                failures.append({"scope":scope,"metric":key,"actual":summary[key],"maximum":threshold})
    return failures


def evaluate(dataset:Dataset, corpus:Path, gates:Gates, *, answers:Answers|None=None,
             rates:Rates|None=None, judge=False, allow_external=False):
    if enabled():
        raise ConfigurationError("Run evaluation in a separate local trust domain, never in enforced governance.")
    if not corpus.is_dir():
        raise ConfigurationError("Benchmark corpus must exist.")
    # Verify labels against corpus identifiers, without following an untrusted path.
    from ..chunking import build_chunks
    records={a.case_id:a for a in answers.records} if answers else {}
    if answers and set(records)!={c.id for c in dataset.cases}:
        raise ConfigurationError("Answer records must exactly match dataset IDs.")
    if gates.require_answers and not answers:
        raise ConfigurationError("Quality gate requires recorded answers.")
    if judge:
        require_external(allow_external)
        if not answers:
            raise ConfigurationError("Judge requires recorded answers.")
    rows=[]
    with patch.dict(os.environ,ENV):
        chunks=build_chunks(corpus)
        labels={c.document for c in chunks}
        if any(not set(c.relevant_documents)<=labels for c in dataset.cases):
            raise ConfigurationError("Golden labels reference unknown corpus documents.")
        corpus_hash=hashlib.sha256(repr([(c.document,c.chunk_id,c.excerpt) for c in chunks]).encode()).hexdigest()
        for case in dataset.cases:
            start=perf_counter()
            if case.strategy=="agentic":
                result=retrieve_agentic(case.question,corpus,dataset.k,profile=case.profile)
                hits,status=result.hits,result.report.status
            else:
                hits=retrieve_knowledge(case.question,corpus,dataset.k,profile=case.profile,strategy=case.strategy)
                status="hits" if hits else "no_evidence"
            elapsed=(perf_counter()-start)*1000
            row={"id":case.id,"domain":case.domain,"strategy":case.strategy,"expected_status":case.expected_status,
                 "status":status,"status_correct":status==case.expected_status,"retrieval_ms":round(elapsed,3),
                 "ranking":ranking([h.document for h in hits],case.relevant_documents,dataset.k) if case.relevant_documents else None,
                 "answer":None,"judge":None}
            if answers:
                ans=records[case.id]
                row["answer"]=replay(case,ans,hits)
                cost=None
                if rates and ans.prompt_tokens is not None:
                    cost=(ans.prompt_tokens*rates.input_usd_per_million+ans.completion_tokens*rates.output_usd_per_million)/1e6
                row["answer"].update({"prompt_tokens":ans.prompt_tokens,"completion_tokens":ans.completion_tokens,
                                      "latency_ms":ans.latency_ms,"estimated_cost_usd":cost})
                if judge and case.expected_status not in {"no_evidence","partial"} and not ans.abstained and hits:
                    row["judge"]=crewai_score(sample(case,ans,hits),allow_external=allow_external)
            rows.append(row)
    overall=_summary(rows)
    by_domain={d:_summary([r for r in rows if r["domain"]==d]) for d in sorted({r["domain"] for r in rows})}
    failures=_failures(overall,gates,bool(answers),"overall")
    if judge and overall["judged_cases"]!=overall["answerable_cases"]:
        failures.append({"scope":"overall","metric":"judge_coverage","actual":overall["judged_cases"],"minimum":overall["answerable_cases"]})
    for domain,summary in by_domain.items():
        failures.extend(_failures(summary,gates,bool(answers),domain))
    return {"schema_version":1,"dataset":dataset.name,"dataset_sha256":_digest(dataset),
            "corpus_sha256":corpus_hash,"answers_sha256":_digest(answers) if answers else None,
            "k":dataset.k,"retrieval_mode":"bm25","answer_mode":"recorded" if answers else "not_evaluated",
            "judge":"crewai" if judge else "none","thresholds":gates.model_dump(),
            "overall":overall,"domains":by_domain,"cases":rows,"failures":failures,"passed":not failures}
