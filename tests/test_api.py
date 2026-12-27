import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from crewai_starter.api import create_app
from crewai_starter.schemas import Article
from crewai_starter.service import ArticleRequest, ServiceError, VERSION

KEY = "test-local-api-key-not-real-" + "x" * 16
HEADERS = {"X-API-Key": KEY}


class APITests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(create_app(KEY))

    def tearDown(self):
        self.client.close()

    def test_health_without_auth(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "version": VERSION})

    @patch("crewai_starter.api.generate_article")
    def test_requires_valid_service_key(self, generate):
        for headers in ({}, {"X-API-Key": "wrong"}):
            response = self.client.post("/v1/articles", json={"topic": "AI"}, headers=headers)
            self.assertEqual(response.status_code, 401)
        generate.assert_not_called()

    @patch("crewai_starter.api.generate_article")
    def test_unconfigured_key_fails_closed(self, generate):
        with TestClient(create_app("")) as client:
            response = client.post("/v1/articles", json={"topic": "AI"}, headers=HEADERS)
            self.assertEqual(response.status_code, 503)
        generate.assert_not_called()

    @patch("crewai_starter.api.generate_article")
    def test_json_response_uses_article_contract(self, generate):
        article = Article(title="Example", content="Text", sources=[])
        generate.return_value = article
        response = self.client.post("/v1/articles", headers=HEADERS, json={
            "topic": "AI", "max_attempts": 3, "require_sources": True
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Article.model_validate(response.json()), article)
        generate.assert_called_once_with(ArticleRequest(topic="AI", max_attempts=3, require_sources=True))

    @patch("crewai_starter.api.generate_article")
    def test_invalid_input_does_not_echo_or_run(self, generate):
        for data in [{"topic": " "}, {"topic": "AI", "max_attempts": 4},
                     {"topic": "AI", "api_key": "private-key"}]:
            response = self.client.post("/v1/articles", headers=HEADERS, json=data)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("private-key", response.text)
        generate.assert_not_called()

    @patch("crewai_starter.api.generate_article")
    def test_errors_have_safe_codes(self, generate):
        for code, status in [("configuration", 503), ("busy", 429),
                             ("invalid_article", 502), ("missing_sources", 502), ("execution", 502)]:
            generate.side_effect = ServiceError(code)
            response = self.client.post("/v1/articles", headers=HEADERS, json={"topic": "AI"})
            self.assertEqual(response.status_code, status)
            self.assertEqual(response.json()["detail"]["code"], code)
            if code == "busy":
                self.assertEqual(response.headers["Retry-After"], "5")

    def test_openapi_has_auth_and_article_schema(self):
        spec = self.client.get("/openapi.json").json()
        self.assertIn("APIKeyHeader", spec["components"]["securitySchemes"])
        self.assertIn("Article", spec["components"]["schemas"])
        self.assertEqual(spec["paths"]["/v1/articles"]["post"]["security"], [{"APIKeyHeader": []}])


if __name__ == "__main__":
    unittest.main()
