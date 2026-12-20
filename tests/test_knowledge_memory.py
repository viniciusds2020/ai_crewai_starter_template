"""Actual local vector retrieval and session isolation; no inference calls."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from crewai_starter import crew, flow, service
from crewai_starter.api import create_app
from crewai_starter.knowledge import KnowledgeHit, retrieve_knowledge, MAX_BYTES
from crewai_starter.memory import MemoryCapacityError, MemorySessionError, MemoryStore
from crewai_starter.retrieval import RetrievalContext
from crewai_starter.schemas import Article
from crewai_starter.settings import ConfigurationError, Settings

KEY = "test-" + "x" * 32


class KnowledgeTests(unittest.TestCase):
    def test_real_qdrant_and_duckdb_retrieve_relevant_document(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / "agents.md").write_text("CrewAI orchestrates agents and workflows.", encoding="utf-8")
            (directory / "garden.txt").write_text("Flowers and plants need water.", encoding="utf-8")
            result = retrieve_knowledge("CrewAI agents", directory)
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0].document, "agents.md")
            self.assertIn("orchestrates", result[0].excerpt)
            self.assertEqual(result[0].chunk_id, retrieve_knowledge("CrewAI", directory)[0].chunk_id)
            self.assertEqual(retrieve_knowledge("unrelatedword", directory), [])

    def test_symlink_excluded(self):
        with TemporaryDirectory() as first, TemporaryDirectory() as second:
            directory = Path(first)
            outside = Path(second) / "private.txt"
            outside.write_text("secret data", encoding="utf-8")
            (directory / "link.txt").symlink_to(outside)
            (directory / "safe.txt").write_text("safe data", encoding="utf-8")
            self.assertEqual([x.document for x in retrieve_knowledge("data", directory)], ["safe.txt"])

    def test_document_limit(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / "large.txt").write_bytes(b"x" * (MAX_BYTES + 1))
            with self.assertRaises(ConfigurationError):
                retrieve_knowledge("knowledge", directory)

    def test_missing_directory(self):
        with TemporaryDirectory() as folder:
            with self.assertRaises(ConfigurationError):
                retrieve_knowledge("knowledge", Path(folder) / "missing")

    def test_private_mode_disables_web_tools_real_crewai(self):
        instance = crew.build_crew("AI", Settings(api_key="fake-test-key"), private_mode=True)
        self.assertFalse(instance.agents[0].tools)
        self.assertFalse(instance.agents[1].tools)

    @patch("crewai_starter.crew.build_crew")
    def test_pass_context_and_validate_citations(self, build):
        hit = KnowledgeHit(document="a.md", chunk_id="1"*32, excerpt="evidence", score=0.9)
        article = Article(title="A", content="Text", knowledge_sources=[hit.model_dump(include={"document","chunk_id"})])
        build.return_value.kickoff.return_value = Mock(pydantic=article)
        self.assertEqual(crew.run_article("AI", retrieval=RetrievalContext(knowledge=[hit])), article)
        self.assertTrue(build.call_args.kwargs["private_mode"])
        self.assertIn("evidence", build.return_value.kickoff.call_args.kwargs["inputs"]["knowledge_context"])

    @patch("crewai_starter.crew.build_crew")
    def test_fabricated_citation_rejected(self, build):
        build.return_value.kickoff.return_value = Mock(pydantic=Article(
            title="A", content="Text", knowledge_sources=[{"document":"made-up.md","chunk_id":"2"*32}]
        ))
        with self.assertRaises(crew.InvalidArticleError):
            crew.run_article("AI")

    @patch("crewai_starter.flow.run_article")
    def test_real_flow_accepts_retrieved_local_citation(self, run):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / "agents.md").write_text("CrewAI orchestration agents", encoding="utf-8")
            hit = retrieve_knowledge("agents", directory)[0]
            run.return_value = Article(title="A", content="Text", knowledge_sources=[
                {"document": hit.document, "chunk_id": hit.chunk_id}
            ])
            with patch.dict(os.environ, {"STARTER_KNOWLEDGE_DIR": folder}):
                article = flow.run_article_flow("agents", use_knowledge=True, require_sources=True)
            self.assertEqual(article.knowledge_sources[0].chunk_id, hit.chunk_id)
            self.assertTrue(run.call_args.kwargs["retrieval"].private_mode)

    @patch("crewai_starter.flow.run_article")
    def test_private_mode_does_not_accept_unverified_web_source(self, run):
        run.return_value = Article(title="A", content="Text", sources=[
            {"title":"Web","url":"https://example.org"}
        ])
        with self.assertRaises(flow.FlowExecutionError) as ctx:
            flow.run_article_flow("AI", memory_notes=[], require_sources=True, max_attempts=1)
        self.assertEqual(ctx.exception.code, "missing_sources")


class MemoryTests(unittest.TestCase):
    def test_isolation_bounded_notes_and_forget(self):
        store = MemoryStore()
        one, two = store.create().memory_session, store.create().memory_session
        for i in range(7):
            self.assertTrue(store.remember(one, f"topic {i}", "A", "x" * 1000))
        notes = store.read(one)
        self.assertEqual(len(notes), 5)
        self.assertEqual(notes[0].topic, "topic 2")
        self.assertEqual(len(notes[0].excerpt), 500)
        self.assertEqual(store.read(two), [])
        notes[0].topic = "changed"
        self.assertEqual(store.read(one)[0].topic, "topic 2")
        self.assertTrue(store.forget(one))
        with self.assertRaises(MemorySessionError):
            store.read(one)

    def test_capacity_expiry(self):
        store = MemoryStore(capacity=1, ttl_seconds=0)
        one = store.create().memory_session
        with self.assertRaises(MemorySessionError):
            store.read(one)
        store = MemoryStore(capacity=1)
        store.create()
        with self.assertRaises(MemoryCapacityError):
            store.create()

    @patch("crewai_starter.flow.run_article_flow")
    def test_service_opt_in_memory_only_receives_own_notes(self, run):
        store = MemoryStore()
        one, two = store.create().memory_session, store.create().memory_session
        run.return_value = Article(title="A", content="Text")
        with patch.object(service, "memory_store", store):
            service.generate_article(service.ArticleRequest(topic="first", memory_session=one))
            service.generate_article(service.ArticleRequest(topic="second", memory_session=two))
            self.assertEqual(run.call_args.kwargs["memory_notes"], [])
            service.generate_article(service.ArticleRequest(topic="third", memory_session=one))
            self.assertEqual([note.topic for note in run.call_args.kwargs["memory_notes"]], ["first"])
            self.assertEqual(len(store.read(one)), 2)
            service.generate_article(service.ArticleRequest(topic="stateless"))
            self.assertNotIn("memory_notes", run.call_args.kwargs)

    @patch("crewai_starter.flow.run_article_flow")
    def test_unknown_token_never_runs_flow(self, run):
        token = MemoryStore().create().memory_session
        with self.assertRaises(service.ServiceError) as ctx:
            service.generate_article(service.ArticleRequest(topic="AI", memory_session=token))
        self.assertEqual(ctx.exception.code, "memory_session")
        run.assert_not_called()

    def test_http_memory_sessions_authenticated_and_forget(self):
        with TestClient(create_app(KEY)) as client:
            self.assertEqual(client.post("/v1/memory/sessions").status_code, 401)
            headers = {"X-API-Key": KEY}
            response = client.post("/v1/memory/sessions", headers=headers)
            self.assertEqual(response.status_code, 201)
            token = response.json()["memory_session"]
            response = client.post("/v1/memory/sessions/forget", headers=headers, json={"memory_session":token})
            self.assertTrue(response.json()["forgotten"])
            self.assertEqual(client.post("/v1/articles", headers=headers, json={"topic":"AI","memory_session":token}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
