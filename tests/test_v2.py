"""Persistence, semantic adapter, metadata-only telemetry and retrieval evaluation."""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from types import SimpleNamespace

import httpx
from crewai_starter import knowledge, flow, crew
from crewai_starter.embeddings import OllamaEmbeddings
from crewai_starter.memory import PersistentMemoryStore, MemorySessionError, MemoryCapacityError
from crewai_starter.observability import record_usage
from crewai_starter.schemas import Article
from crewai_starter.evaluate import evaluate
from crewai_starter.settings import ConfigurationError


class PersistenceTests(TestCase):
    def test_index_reused_and_rebuilt_on_change(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir()
            doc = docs / "a.md"
            doc.write_text("CrewAI agents", encoding="utf-8")
            with patch.dict(os.environ, {"STARTER_STATE_DIR": str(root / "state"), "STARTER_RETRIEVAL_MODE": "lexical"}):
                first = knowledge.retrieve_knowledge("agents", docs)
                self.assertTrue(first)
                with patch.object(knowledge, "lexical_vector", wraps=knowledge.lexical_vector) as vector:
                    self.assertEqual(first, knowledge.retrieve_knowledge("agents", docs))
                    self.assertEqual(vector.call_count, 1)
                doc.write_text("DuckDB analytics", encoding="utf-8")
                self.assertEqual(knowledge.retrieve_knowledge("agents", docs), [])
                self.assertEqual(knowledge.retrieve_knowledge("DuckDB", docs)[0].document, "a.md")
                self.assertTrue((root / "state" / "knowledge.duckdb").is_file())

    def test_session_reopen_isolation_forget_and_capacity(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "sessions.sqlite3"
            first = PersistentMemoryStore(db, capacity=2)
            token = first.create().memory_session
            second = PersistentMemoryStore(db, capacity=2)
            other = second.create().memory_session
            with self.assertRaises(MemoryCapacityError):
                second.create()
            for i in range(7):
                first.remember(token, str(i), "title", "note")
            self.assertEqual([n.topic for n in second.read(token)], ["2", "3", "4", "5", "6"])
            self.assertEqual(second.read(other), [])
            self.assertTrue(second.forget(token))
            self.assertFalse(first.remember(token, "x", "x", "x"))
            with self.assertRaises(MemorySessionError):
                first.read(token)
            self.assertNotIn(token.encode(), db.read_bytes())

    def test_persistent_expiry(self):
        with TemporaryDirectory() as tmp:
            store = PersistentMemoryStore(Path(tmp) / "sessions.sqlite3", ttl_seconds=0)
            token = store.create().memory_session
            with self.assertRaises(MemorySessionError):
                store.read(token)


class SemanticTests(TestCase):
    @patch("crewai_starter.embeddings.httpx.Client")
    def test_api_contract(self, client):
        post = client.return_value.__enter__.return_value.post
        post.return_value.json.return_value = {"embeddings": [[1.0, 0.0]]}
        self.assertEqual(OllamaEmbeddings().encode(["test"]), [[1.0, 0.0]])
        self.assertTrue(post.call_args.args[0].endswith("/api/embed"))
        self.assertFalse(post.call_args.kwargs["json"]["truncate"])

    @patch("crewai_starter.embeddings.httpx.Client")
    def test_invalid_vectors_fail_closed(self, client):
        client.return_value.__enter__.return_value.post.return_value.json.return_value = {"embeddings": [[float("nan")]]}
        with self.assertRaises(ConfigurationError):
            OllamaEmbeddings().encode(["test"])

    @patch("crewai_starter.embeddings.OllamaEmbeddings.encode")
    def test_real_dense_qdrant_search_without_lexical_overlap(self, encode):
        def vectors(texts):
            return [[0.0, 1.0] if "garden" in t else [1.0, 0.0] for t in texts]
        encode.side_effect = vectors
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "STARTER_RETRIEVAL_MODE": "semantic", "STARTER_STATE_DIR": "",
        }):
            docs = Path(tmp)
            (docs / "a.md").write_text("automobile", encoding="utf-8")
            (docs / "b.md").write_text("garden", encoding="utf-8")
            hits = knowledge.retrieve_knowledge("car", docs)
            self.assertEqual([hit.document for hit in hits], ["a.md"])


class TelemetryTests(TestCase):
    @patch("crewai_starter.observability.httpx.Client")
    @patch("crewai_starter.crew.build_crew")
    def test_trace_payload_redaction_and_usage(self, build, http):
        article = Article(title="secret title", content="secret content")
        build.return_value.kickoff.return_value = Mock(pydantic=article, token_usage=SimpleNamespace(
            prompt_tokens=100, completion_tokens=20, total_tokens=120))
        post = http.return_value.__enter__.return_value.post
        post.return_value.json.return_value = {}
        with patch.dict(os.environ, {"STARTER_TELEMETRY": "true", "LANGFUSE_BASE_URL": "http://localhost:3000",
                                     "LANGFUSE_PUBLIC_KEY": "public-key", "LANGFUSE_SECRET_KEY": "secret-key",
                                     "STARTER_INPUT_USD_PER_MTOK": "1", "STARTER_OUTPUT_USD_PER_MTOK": "2"}):
            self.assertEqual(flow.run_article_flow("secret topic"), article)
        payload = str(post.call_args.kwargs["json"])
        for secret in ("secret title", "secret content", "secret topic", "secret-key"):
            self.assertNotIn(secret, payload)
        for expected in ("crew-kickoff", "crew-attempt", "article-flow", "starter.total_tokens", "starter.estimated_cost_usd"):
            self.assertIn(expected, payload)
        self.assertEqual(post.call_args.kwargs["headers"]["x-langfuse-ingestion-version"], "4")

    @patch("crewai_starter.observability.httpx.Client")
    @patch("crewai_starter.flow.run_article")
    def test_export_failure_does_not_fail_generation(self, run, http):
        run.return_value = Article(title="A", content="B")
        http.return_value.__enter__.return_value.post.side_effect = httpx.ConnectError("failure")
        with patch.dict(os.environ, {"STARTER_TELEMETRY": "true", "LANGFUSE_BASE_URL": "http://localhost:3000",
                                     "LANGFUSE_PUBLIC_KEY": "p", "LANGFUSE_SECRET_KEY": "s"}):
            self.assertEqual(flow.run_article_flow("test"), run.return_value)

    def test_cost_optional(self):
        attrs = {}
        with patch.dict(os.environ, {"STARTER_INPUT_USD_PER_MTOK": "", "STARTER_OUTPUT_USD_PER_MTOK": ""}):
            record_usage(attrs, SimpleNamespace(prompt_tokens=5, completion_tokens=2, total_tokens=7))
        self.assertEqual(attrs["starter.total_tokens"], 7)
        self.assertNotIn("starter.estimated_cost_usd", attrs)


class EvaluationTests(TestCase):
    def test_regression_fixture(self):
        self.assertEqual(evaluate(), {"queries": 4, "recall_at_4": 1.0, "mrr_at_4": 1.0, "abstention_accuracy": 1.0})
