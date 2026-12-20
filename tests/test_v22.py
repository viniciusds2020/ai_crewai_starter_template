"""Routing, semantic segmentation, parent-child provenance and reranking regression tests."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

import duckdb
from fastapi.testclient import TestClient
from pydantic import ValidationError

from crewai_starter import routing, service, flow
from crewai_starter.api import create_app
from crewai_starter.advanced_retrieval import RetrievalOptions, build_units, tei_scores, _semantic_ranges
from crewai_starter.chunking import Chunk, build_chunks
from crewai_starter.knowledge import retrieve_knowledge
from crewai_starter.retrieval import prepare_context
from crewai_starter.schemas import Article
from crewai_starter.settings import ConfigurationError


class RoutingTests(TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"STARTER_ROUTER_MODE": "rules"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_bilingual_profiles_and_coverage(self):
        cases = {
            "Art. 5 da lei": ("legal","search"),
            "Diagnóstico do erro E104": ("technical","search"),
            "Consulta SQL da tabela": ("structured","search"),
            "Modelo de petição inicial e lei": ("petition","search"),
            "Resuma o relatório extenso": ("long_document","summary"),
            "Visão geral do manual": ("technical","overview"),
            "Posts do LinkedIn": ("linkedin","search"),
            "Review Instagram": ("instagram","search"),
            "Facebook report": (None,"search"),
            "Post no X": ("x","search"),
            "Unclear subject": (None,"search"),
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                route = routing.resolve_route(query, "auto")
                self.assertEqual((route.profile, route.strategy), expected)

    @patch("crewai_starter.routing._crewai_route")
    def test_explicit_override_and_no_agent_call(self, agent):
        with patch.dict(os.environ, {"STARTER_ROUTER_MODE": "crewai"}):
            decision = routing.resolve_route("lei", "technical", "overview")
        self.assertEqual((decision.profile,decision.strategy,decision.method), ("technical","overview","explicit"))
        agent.assert_not_called()

    @patch("crewai_starter.routing.build_router_crew")
    def test_native_agent_output_and_fallback(self, build):
        kickoff = build.return_value.kickoff
        kickoff.return_value = SimpleNamespace(pydantic=routing.RouteChoice(profile="structured",strategy="search"))
        with patch.dict(os.environ, {"STARTER_ROUTER_MODE": "crewai"}):
            decision = routing.resolve_route("query", "auto")
            self.assertEqual(decision.method,"crewai")
            self.assertEqual(decision.profile,"structured")
            self.assertEqual(kickoff.call_args.kwargs,{"inputs":{"topic":"query"}})
            kickoff.return_value = SimpleNamespace(pydantic={"profile": "../../secret", "strategy":"search"})
            fallback = routing.resolve_route("manual", "auto")
            self.assertEqual((fallback.profile,fallback.method),("technical","rules_fallback"))

    def test_actual_crewai_router_has_no_tools(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake-test-key"}):
            crew = routing.build_router_crew()
        self.assertEqual(len(crew.agents),1)
        self.assertFalse(crew.agents[0].tools)
        self.assertIs(crew.tasks[0].output_pydantic,routing.RouteChoice)

    def test_api_accepts_auto_and_requires_knowledge(self):
        self.assertEqual(service.ArticleRequest(topic="manual",use_knowledge=True,knowledge_profile="auto").knowledge_profile,"auto")
        with self.assertRaises(ValidationError):
            service.ArticleRequest(topic="manual",knowledge_profile="auto")
        with self.assertRaises(ValidationError):
            service.ArticleRequest(topic="manual",use_knowledge=True,knowledge_profile="../secret")
        key = "test-"+ "x"*32
        with patch("crewai_starter.api.generate_article", return_value=Article(title="A",content="B")) as gen:
            response = TestClient(create_app(key)).post("/v1/articles",headers={"X-API-Key":key},
                json={"topic":"manual","use_knowledge":True,"knowledge_profile":"auto"})
        self.assertEqual(response.status_code,200)
        self.assertEqual(gen.call_args.args[0].knowledge_profile,"auto")


class RetrievalTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.docs = self.root / "docs"
        self.docs.mkdir()
        self.env = patch.dict(os.environ, {"STARTER_STATE_DIR":"", "STARTER_RETRIEVAL_MODE":"bm25",
                                            "STARTER_ROUTER_MODE":"rules","STARTER_CHUNKING_MODE":"fixed",
                                            "STARTER_PARENT_CHILD":"false","STARTER_RERANK_MODE":"none",
                                            "STARTER_KNOWLEDGE_DIR":str(self.docs)})
        self.env.start()
        self.addCleanup(self.env.stop)
        _semantic_ranges.cache_clear()
        self.addCleanup(_semantic_ranges.cache_clear)

    def write(self, name, content):
        path = self.docs / name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(content,encoding="utf-8")

    def test_auto_profile_and_auto_summary(self):
        self.write("technical/manual.md", "# Manual\n## Installation\nConfigure equipment.")
        self.write("legal/law.md", "Art. 1. Installation of equipment.")
        hits = retrieve_knowledge("manual installation",self.docs,profile="auto")
        self.assertTrue(hits)
        self.assertTrue(all(h.profile=="technical" for h in hits))
        context = prepare_context("Resuma o manual",use_knowledge=True,knowledge_profile="auto")
        self.assertEqual(context.strategy,"summary")
        self.assertEqual(context.route.profile,"technical")
        self.assertTrue(context.knowledge)

    def test_auto_missing_profile_does_not_broaden(self):
        self.write("legal/law.md","Art. 1. Manual de instruções")
        self.assertEqual(retrieve_knowledge("manual",self.docs,profile="auto"),[])

    def test_parent_child_search_expands_and_deduplicates(self):
        self.write("technical/manual.txt", "Falha E104 indica problema. " + "Contexto de correção e diagnóstico. "*25)
        parents = build_chunks(self.docs)
        with patch.dict(os.environ,{"STARTER_PARENT_CHILD":"true"}):
            hits = retrieve_knowledge("E104 diagnóstico",self.docs,profile="technical")
        self.assertEqual(len(hits),1)
        self.assertEqual(hits[0].chunk_id,parents[0].chunk_id)
        self.assertIn(hits[0].matched_excerpt,hits[0].excerpt)
        self.assertGreater(len(hits[0].excerpt),len(hits[0].matched_excerpt))
        self.assertNotEqual(hits[0].matched_chunk_id,hits[0].chunk_id)

    @patch("crewai_starter.embeddings.OllamaEmbeddings.encode")
    def test_semantic_boundaries_change_at_topic_shift_and_cache(self, encode):
        c = Chunk("doc.txt","generic","","text",
                  "Cats are small animals. Cats like sleeping. Databases store records. Databases execute queries.")
        encode.side_effect = lambda texts: [[1.,0.] if "Cats" in text else [0.,1.] for text in texts]
        options = RetrievalOptions(chunking="semantic",parent_child=True)
        units = build_units([c],options)
        self.assertEqual(len(units),2)
        self.assertIn("Cats",units[0].search.excerpt)
        self.assertNotIn("Databases",units[0].search.excerpt)
        self.assertEqual(units[0].evidence,c)
        self.assertEqual(build_units([c],options), units)
        self.assertEqual(encode.call_count,1)

    @patch("crewai_starter.embeddings.OllamaEmbeddings.encode")
    def test_records_and_social_are_atomic(self, encode):
        chunks=[Chunk("data.csv","structured","","row 1","x "*1000),
                Chunk("posts.jsonl","linkedin","","post 1","y "*1000)]
        units=build_units(chunks,RetrievalOptions(chunking="semantic",parent_child=True))
        self.assertEqual([u.search for u in units],chunks)
        encode.assert_not_called()

    def test_persistent_parent_mapping_migrates_and_survives(self):
        self.write("technical/manual.txt", "E104 network error. " + "Technical context information. "*25)
        state = self.root/"state"
        with patch.dict(os.environ, {"STARTER_STATE_DIR":str(state),"STARTER_RETRIEVAL_MODE":"lexical"}):
            before=retrieve_knowledge("E104",self.docs)
            with patch.dict(os.environ,{"STARTER_PARENT_CHILD":"true"}):
                expanded=retrieve_knowledge("E104", self.docs)
                again=retrieve_knowledge("E104", self.docs)
        self.assertEqual(expanded,again)
        self.assertEqual(expanded[0].chunk_id,before[0].chunk_id)
        with duckdb.connect(str(state/"knowledge.duckdb"),read_only=True) as db:
            count=db.execute("SELECT count(*) FROM chunks WHERE chunk_id<>parent_chunk_id").fetchone()[0]
        self.assertGreater(count,0)

    def test_offline_reranking_preserves_scores_and_has_no_network(self):
        self.write("technical/a.md","## Erro E104\nDiagnóstico e correção.")
        self.write("technical/b.md","E104 E104 E104")
        with patch.dict(os.environ,{"STARTER_RERANK_MODE":"lexical"}), patch("crewai_starter.knowledge.tei_scores") as remote:
            hits=retrieve_knowledge("Erro E104",self.docs)
        self.assertEqual(hits[0].document,"technical/a.md")
        self.assertIsNotNone(hits[0].rerank_score)
        remote.assert_not_called()

    def test_invalid_configuration_fails_closed(self):
        self.write("a.md","knowledge")
        with patch.dict(os.environ,{"STARTER_SEMANTIC_THRESHOLD":"nan"}):
            with self.assertRaises(ConfigurationError):
                retrieve_knowledge("knowledge",self.docs)

    @patch("crewai_starter.knowledge.tei_scores")
    def test_tei_second_stage_changes_ranking(self, rerank):
        self.write("generic/a.md","target target target exact")
        self.write("generic/b.md","target alternate")
        before=retrieve_knowledge("target",self.docs)
        self.assertEqual(len(before),2)
        rerank.return_value={0:.1,1:.9}
        with patch.dict(os.environ,{"STARTER_RERANK_MODE":"tei"}):
            after=retrieve_knowledge("target",self.docs)
        self.assertEqual(after[0].document,before[1].document)
        self.assertEqual(after[0].rerank_score,.9)
        self.assertEqual(after[0].score,before[1].score)

    @patch("crewai_starter.knowledge.tei_scores",return_value={0:0.0,1:1.0})
    def test_exact_legal_preserved_under_rerank(self, rerank):
        self.write("legal/law.md","Art. 5. Autorização\nArt. 50. Autorização")
        with patch.dict(os.environ,{"STARTER_RERANK_MODE":"tei"}):
            hits=retrieve_knowledge("Art. 5 autorização",self.docs,profile="legal")
        self.assertIn("Art. 5",hits[0].section)
        self.assertNotIn("Art. 50",hits[0].section)

    @patch("crewai_starter.advanced_retrieval.httpx.Client")
    def test_tei_http_contract_and_invalid_response(self, client):
        post=client.return_value.__enter__.return_value.post
        post.return_value.json.return_value=[{"index":1,"score":0.8},{"index":0,"score":0.2}]
        self.assertEqual(tei_scores("q",["a","b"]),{1:.8,0:.2})
        self.assertEqual(post.call_args.kwargs["json"],{"query":"q","texts":["a","b"],"return_text":False})
        post.return_value.json.return_value=[{"index":0,"score":0.2},{"index":0,"score":0.8}]
        with self.assertRaises(ConfigurationError):
            tei_scores("q",["a","b"])

    @patch("crewai_starter.flow.run_article")
    def test_flow_validates_only_parent_citation(self, run):
        self.write("technical/manual.txt","E104 diagnosis. "+"Corrective action and context. "*25)
        with patch.dict(os.environ,{"STARTER_PARENT_CHILD":"true"}):
            hit=retrieve_knowledge("E104",self.docs)[0]
            run.return_value=Article(title="A",content="B",knowledge_sources=[{"document":hit.document,"chunk_id":hit.matched_chunk_id}])
            with self.assertRaises(flow.FlowExecutionError) as cm:
                flow.run_article_flow("E104",use_knowledge=True,require_sources=True,max_attempts=1)
            self.assertEqual(cm.exception.code,"invalid_article")
            run.return_value=Article(title="A",content="B",knowledge_sources=[{"document":hit.document,"chunk_id":hit.chunk_id}])
            result=flow.run_article_flow("E104",use_knowledge=True,require_sources=True,max_attempts=1)
            self.assertEqual(result.knowledge_sources[0].chunk_id,hit.chunk_id)
