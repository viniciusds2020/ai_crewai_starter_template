import unittest
from unittest.mock import patch

from pydantic import ValidationError

from crewai_starter import service
from crewai_starter.flow import FlowExecutionError
from crewai_starter.schemas import Article
from crewai_starter.settings import ConfigurationError


def example_article():
    return Article(title="Example", content="Synthetic article", sources=[])


class ServiceTests(unittest.TestCase):
    @patch("crewai_starter.flow.run_article_flow")
    def test_service_calls_flow_with_fixed_boundaries(self, run):
        run.return_value = example_article()
        request = service.ArticleRequest(topic="  AI  ", max_attempts=3, require_sources=True)
        self.assertEqual(service.generate_article(request), example_article())
        run.assert_called_once_with("AI", max_attempts=3, require_sources=True)

    def test_bad_request_rejected(self):
        for data in [
            {"topic": " "}, {"topic": "x" * 501}, {"topic": "AI", "max_attempts": 4},
            {"topic": "AI", "config_dir": "/tmp"}, {"topic": "AI", "require_sources": "true"},
        ]:
            with self.subTest(data=data):
                with self.assertRaises(ValidationError):
                    service.ArticleRequest.model_validate(data)

    @patch("crewai_starter.flow.run_article_flow", side_effect=ConfigurationError("private key"))
    def test_configuration_error_sanitized(self, _):
        with self.assertRaises(service.ServiceError) as ctx:
            service.generate_article(service.ArticleRequest(topic="AI"))
        self.assertEqual(ctx.exception.code, "configuration")
        self.assertNotIn("private key", str(ctx.exception))

    @patch("crewai_starter.flow.run_article_flow", side_effect=FlowExecutionError("missing_sources", 2))
    def test_flow_error_mapped(self, _):
        with self.assertRaises(service.ServiceError) as ctx:
            service.generate_article(service.ArticleRequest(topic="AI"))
        self.assertEqual(ctx.exception.code, "missing_sources")

    @patch("crewai_starter.service._run_flow", side_effect=RuntimeError("sensitive error"))
    def test_unexpected_error_sanitized_and_slot_released(self, _):
        request = service.ArticleRequest(topic="AI")
        for _ in range(2):
            with self.assertRaises(service.ServiceError) as ctx:
                service.generate_article(request)
            self.assertEqual(ctx.exception.code, "execution")
            self.assertNotIn("sensitive error", str(ctx.exception))

    @patch("crewai_starter.service._run_flow")
    def test_busy_returns_without_running_crew(self, run):
        service._slots.acquire()
        try:
            with self.assertRaises(service.ServiceError) as ctx:
                service.generate_article(service.ArticleRequest(topic="AI"))
            self.assertEqual(ctx.exception.code, "busy")
            run.assert_not_called()
        finally:
            service._slots.release()

    @patch("crewai_starter.service._run_flow", return_value=None)
    def test_invalid_article_rejected(self, _):
        with self.assertRaises(service.ServiceError) as ctx:
            service.generate_article(service.ArticleRequest(topic="AI"))
        self.assertEqual(ctx.exception.code, "invalid_article")


if __name__ == "__main__":
    unittest.main()
