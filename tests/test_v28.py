"""Offline Agentic RAG tests for plans, budgets, evidence, API and Flow."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from crewai_starter.agentic.retriever import (
    MAX_CALLS, Plan, Step, retrieve_agentic, rules_plan, cited_coverage,
)
from crewai_starter.api import create_app
from crewai_starter.knowledge import retrieve_knowledge
from crewai_starter.flow import run_article_flow, FlowExecutionError
from crewai_starter.schemas import Article
from crewai_starter.settings import ConfigurationError

ENV = {
    "STARTER_GOVERNANCE_MODE":"local", "STARTER_AGENTIC_PLANNER":"rules",
    "STARTER_RETRIEVAL_MODE":"bm25", "STARTER_ENTERPRISE_SNAPSHOT":"",
    "STARTER_MULTIMODAL_SNAPSHOT":"", "STARTER_STATE_DIR":"",
    "STARTER_CHUNKING_MODE":"fixed", "STARTER_PARENT_CHILD":"false",
    "STARTER_RERANK_MODE":"none", "STARTER_TELEMETRY":"false",
    "STARTER_ROUTER_MODE":"rules",
}


class AgenticTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = patch.dict(os.environ, {**ENV, "STARTER_KNOWLEDGE_DIR":str(self.root)})
        self.env.start()
        self.addCleanup(self.env.stop)
        (self.root/"retention.md").write_text("# Retention policy\nRetention policy: invoices retained seven years.")
        (self.root/"rpo.md").write_text("# Recovery RPO\nRecovery RPO: 15 minutes.")
        (self.root/"latency.md").write_text("# Latency threshold\nLatency threshold: 800 milliseconds.")

    def test_bilingual_decomposition_and_bounded_merging(self):
        plan = rules_plan("retenção e recuperação; latência e auditoria e disponibilidade")
        self.assertEqual(len(plan.steps),4)
        self.assertIn("disponibilidade",plan.steps[-1].query)
        self.assertEqual(len(rules_plan("queue and latency").steps),2)
        self.assertEqual(rules_plan("service dependencies").steps[0].strategy,"graph")

    def test_multi_facet_provenance_and_dispatch(self):
        result = retrieve_agentic("retention policy and recovery RPO", limit=2)
        self.assertEqual(result.report.status,"covered")
        self.assertEqual(result.report.retrieval_calls,2)
        self.assertEqual({h.document for h in result.hits},{"retention.md","rpo.md"})
        self.assertEqual(len({(h.document,h.chunk_id) for h in result.hits}),2)
        for step in result.report.steps:
            self.assertTrue(cited_coverage(result.report, result.hits, result.hits))
            self.assertTrue(step.covered)
            self.assertEqual(step.missing_terms,[])
            self.assertTrue(all(any(c.chunk_id == h.chunk_id and c.locator == h.locator for h in result.hits) for c in step.evidence))
        self.assertEqual(retrieve_knowledge("retention policy and recovery RPO", strategy="agentic",limit=2),result.hits)

    def test_gap_after_budget_and_no_match(self):
        result = retrieve_agentic("retention policy and unobtainium")
        self.assertEqual(result.report.status,"partial")
        self.assertEqual(result.report.steps[1].strategies,["search","graph"])
        self.assertEqual(result.report.steps[1].missing_terms,["unobtainium"])
        none = retrieve_agentic("unobtainium")
        self.assertEqual(none.hits,[])
        self.assertEqual(none.report.status,"no_evidence")
        squeezed = retrieve_agentic("retention policy and recovery RPO",limit=1)
        self.assertEqual(squeezed.report.status,"partial")

    def test_budget_and_scope_never_broaden(self):
        with patch("crewai_starter.knowledge.retrieve_knowledge",return_value=[]) as retrieve:
            result = retrieve_agentic("alpha; beta; gamma; delta; epsilon",profile="legal")
        self.assertEqual(retrieve.call_count,MAX_CALLS)
        self.assertEqual(result.report.retrieval_calls,MAX_CALLS)
        for call in retrieve.call_args_list:
            self.assertEqual(call.kwargs["profile"],"legal")
            self.assertIn(call.kwargs["strategy"],["search","graph"])
            self.assertEqual(call.kwargs["limit"],5)

    def test_shared_evidence_deduplicated(self):
        (self.root/"combined.md").write_text("uniqueone uniquetwo")
        result = retrieve_agentic("uniqueone and uniquetwo")
        self.assertEqual(result.report.status,"covered")
        self.assertEqual(len(result.hits),1)
        self.assertEqual(result.report.steps[0].evidence,result.report.steps[1].evidence)

    def test_model_plan_valid_and_scope_change_fallback(self):
        question="retention policy and recovery RPO"
        with patch.dict(os.environ,{"STARTER_AGENTIC_PLANNER":"crewai"}):
            with patch("crewai_starter.agentic.retriever.build_planner_crew") as builder:
                kickoff=builder.return_value.kickoff
                kickoff.return_value=SimpleNamespace(pydantic=Plan(steps=[
                    Step(query="recovery RPO",strategy="search"), Step(query="retention policy",strategy="graph")]))
                result=retrieve_agentic(question)
                self.assertEqual(result.report.planner,"crewai")
                self.assertEqual(result.report.steps[0].query,"recovery RPO")
                self.assertNotIn("invoices",str(kickoff.call_args))
                kickoff.return_value=SimpleNamespace(pydantic=Plan(steps=[Step(query="different scope")]))
                self.assertEqual(retrieve_agentic(question).report.planner,"rules_fallback")
                kickoff.side_effect=RuntimeError("provider failure")
                self.assertEqual(retrieve_agentic(question).report.planner,"rules_fallback")

    def test_missing_sources_prevents_generation(self):
        with patch("crewai_starter.flow.run_article") as run:
            with self.assertRaises(FlowExecutionError) as exc:
                run_article_flow("retention policy and unobtainium",use_knowledge=True,knowledge_strategy="agentic")
            self.assertEqual(exc.exception.code,"missing_sources")
            self.assertEqual(exc.exception.attempts,0)
            run.assert_not_called()

    def test_generation_requires_citations_for_every_facet(self):
        def fake(topic,**kwargs):
            hits=kwargs["retrieval"].knowledge
            return Article(title="A",content="B",knowledge_sources=[hits[0].model_dump(include={"document","chunk_id"})])
        with patch("crewai_starter.flow.run_article",side_effect=fake):
            with self.assertRaises(FlowExecutionError) as exc:
                run_article_flow("retention policy and recovery RPO",use_knowledge=True,knowledge_strategy="agentic",max_attempts=1)
            self.assertEqual(exc.exception.code,"missing_sources")
        def good(topic,**kwargs):
            return Article(title="A",content="B",knowledge_sources=[h.model_dump(include={"document","chunk_id"}) for h in kwargs["retrieval"].knowledge])
        with patch("crewai_starter.flow.run_article",side_effect=good):
            article=run_article_flow("retention policy and recovery RPO",use_knowledge=True,knowledge_strategy="agentic")
            self.assertEqual(len(article.knowledge_sources),2)

    def test_memory_and_limit_restrictions(self):
        with self.assertRaises(ConfigurationError):
            run_article_flow("retention policy",use_knowledge=True,knowledge_strategy="agentic",memory_notes=[])
        with self.assertRaises(ConfigurationError):
            retrieve_agentic("retention policy",limit=6)
        with self.assertRaises(ConfigurationError):
            retrieve_agentic("x"*501)

    def test_api_reports_gaps(self):
        client=TestClient(create_app("local-key-"*4))
        result=client.post("/v1/knowledge/query",headers={"X-API-Key":"local-key-"*4},
            json={"topic":"retention policy and unobtainium","strategy":"agentic"})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()["agentic_report"]["status"],"partial")
        bad=client.post("/v1/knowledge/query",headers={"X-API-Key":"local-key-"*4},
            json={"topic":"retention policy","strategy":"agentic","limit":6})
        self.assertEqual(bad.status_code,422,bad.text)


if __name__ == "__main__":
    unittest.main()
