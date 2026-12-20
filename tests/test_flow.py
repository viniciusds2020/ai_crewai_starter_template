"""Integration tests for actual CrewAI routing with a mocked crew boundary."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from crewai_starter.cli import main
from crewai_starter.crew import InvalidArticleError
from crewai_starter.flow import ArticleFlow, ArticleFlowState, FlowExecutionError, run_article_flow
from crewai_starter.schemas import Article
from crewai_starter.settings import ConfigurationError


def article(with_sources=True):
    return Article(
        title="Example", content="Synthetic article",
        sources=[{"title": "Example", "url": "https://example.org"}] if with_sources else [],
    )


class FlowTests(unittest.TestCase):
    def new_flow(self, **kwargs):
        return ArticleFlow(
            initial_state=ArticleFlowState(topic="AI", **kwargs),
            tracing=False, suppress_flow_events=True,
        )

    @patch("crewai_starter.flow.run_article")
    def test_real_flow_success_first_attempt(self, run):
        run.return_value = article()
        flow = self.new_flow()
        flow.kickoff()
        self.assertEqual(flow.state.status, "succeeded")
        self.assertEqual(flow.state.attempts, 1)
        self.assertEqual(flow.state.article, article())
        self.assertIsNone(flow.state.failure_code)
        run.assert_called_once()

    @patch("crewai_starter.flow.run_article")
    def test_invalid_output_then_success(self, run):
        run.side_effect = [InvalidArticleError("bad output"), article()]
        flow = self.new_flow()
        flow.kickoff()
        self.assertEqual(flow.state.status, "succeeded")
        self.assertEqual(flow.state.attempts, 2)
        self.assertEqual(run.call_count, 2)

    @patch("crewai_starter.flow.run_article")
    def test_bounded_retries(self, run):
        run.side_effect = InvalidArticleError("bad output")
        flow = self.new_flow(max_attempts=3)
        flow.kickoff()
        self.assertEqual(flow.state.status, "failed")
        self.assertEqual(flow.state.failure_code, "invalid_article")
        self.assertEqual(flow.state.attempts, 3)
        self.assertIsNone(flow.state.article)
        self.assertEqual(run.call_count, 3)

    @patch("crewai_starter.flow.run_article")
    def test_source_policy_can_retry(self, run):
        run.side_effect = [article(False), article(True)]
        flow = self.new_flow(require_sources=True)
        flow.kickoff()
        self.assertEqual(flow.state.status, "succeeded")
        self.assertEqual(flow.state.attempts, 2)

    @patch("crewai_starter.flow.run_article")
    def test_source_policy_exhausted(self, run):
        run.return_value = article(False)
        with self.assertRaises(FlowExecutionError) as ctx:
            run_article_flow("AI", require_sources=True, max_attempts=1)
        self.assertEqual(ctx.exception.code, "missing_sources")
        self.assertEqual(ctx.exception.attempts, 1)
        run.assert_called_once()

    @patch("crewai_starter.flow.run_article")
    def test_no_sources_allowed_by_default(self, run):
        run.return_value = article(False)
        self.assertEqual(run_article_flow("AI"), article(False))
        run.assert_called_once()

    @patch("crewai_starter.flow.run_article", side_effect=RuntimeError("private provider error"))
    def test_provider_failure_is_not_retried_or_leaked(self, run):
        with self.assertRaises(FlowExecutionError) as ctx:
            run_article_flow("AI")
        self.assertEqual(ctx.exception.code, "execution")
        self.assertNotIn("private provider error", str(ctx.exception))
        run.assert_called_once()

    @patch("crewai_starter.flow.run_article", side_effect=ConfigurationError("bad settings"))
    def test_configuration_error_not_retried(self, run):
        with self.assertRaises(ConfigurationError):
            run_article_flow("AI")
        run.assert_called_once()

    @patch("crewai_starter.flow.run_article")
    def test_blank_topic_and_invalid_attempts(self, run):
        for topic, count in [(" ", 1), ("AI", 0), ("AI", 4)]:
            with self.subTest(topic=topic, count=count):
                with self.assertRaises(ConfigurationError):
                    run_article_flow(topic, max_attempts=count)
        run.assert_not_called()

    @patch("crewai_starter.flow.run_article")
    def test_passes_custom_parameters(self, run):
        run.return_value = article()
        run_article_flow("  AI  ", config_dir=Path("custom"), verbose=True)
        run.assert_called_once_with("AI", verbose=True, config_dir=Path("custom"))

    @patch("crewai_starter.flow.run_article")
    def test_invalid_article_after_mutation(self, run):
        invalid = article()
        invalid.title = ""
        run.return_value = invalid
        with self.assertRaises(FlowExecutionError) as ctx:
            run_article_flow("AI", max_attempts=1)
        self.assertEqual(ctx.exception.code, "invalid_article")

    @patch("crewai_starter.flow.run_article")
    def test_cli_end_to_end_real_flow_writes_json(self, run):
        run.return_value = article()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.json"
            self.assertEqual(main(["--topic", "AI", "--output", str(path), "--require-sources"]), 0)
            self.assertEqual(Article.model_validate_json(path.read_text()), article())

    @patch("crewai_starter.flow.run_article")
    def test_cli_end_to_end_failure_creates_no_file(self, run):
        run.return_value = article(False)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.md"
            self.assertEqual(main(["--topic", "AI", "--output", str(path),
                                   "--require-sources", "--max-attempts", "1"]), 1)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
