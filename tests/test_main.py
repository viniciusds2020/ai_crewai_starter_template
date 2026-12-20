import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import main


class SettingsTests(unittest.TestCase):
    @patch("main.load_dotenv")
    def test_missing_key(self, _):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(main.ConfigurationError):
                main.Settings.from_env()

    @patch("main.load_dotenv")
    def test_default_model_and_redacted_repr(self, _):
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake-token"}, clear=True):
            settings = main.Settings.from_env()
        self.assertEqual(settings.model, main.DEFAULT_MODEL)
        self.assertNotIn("fake-token", repr(settings))

    @patch("main.load_dotenv")
    def test_custom_model(self, _):
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake", "GROQ_MODEL": "llama-3.3-70b-versatile"}, clear=True):
            self.assertEqual(main.Settings.from_env().model, "llama-3.3-70b-versatile")

    def test_blank_topic(self):
        with self.assertRaises(main.ConfigurationError):
            main.build_crew(" ")


class CLITests(unittest.TestCase):
    @patch("main.run", return_value="# Test article")
    def test_writes_markdown(self, run):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.md"
            self.assertEqual(main.main(["--topic", "AI architecture", "--output", str(path)]), 0)
            self.assertEqual(path.read_text(), "# Test article\n")
            run.assert_called_once_with("AI architecture", verbose=False)

    @patch("main.run")
    def test_existing_output_not_overwritten(self, run):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.md"
            path.write_text("keep")
            with self.assertRaises(SystemExit) as exc:
                main.main(["--output", str(path)])
            self.assertEqual(exc.exception.code, 2)
            self.assertEqual(path.read_text(), "keep")
            run.assert_not_called()

    @patch("main.run", side_effect=main.ConfigurationError("Missing key"))
    def test_configuration_failure(self, _):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.md"
            self.assertEqual(main.main(["--output", str(path)]), 2)
            self.assertFalse(path.exists())

    @patch("main.build_crew")
    def test_empty_result_rejected(self, build):
        build.return_value.kickoff.return_value = Mock(raw="  ")
        with self.assertRaises(RuntimeError):
            main.run("AI")


class CrewWiringTests(unittest.TestCase):
    def test_real_crewai_construction_without_api_call(self):
        crew = main.build_crew("AI architecture", main.Settings(api_key="fake-test-key"))
        self.assertEqual([agent.role for agent in crew.agents], ["Senior Researcher", "Technical Writer"])
        self.assertEqual(crew.tasks[1].context, [crew.tasks[0]])
        self.assertEqual(len(crew.agents[0].tools), 1)
        self.assertFalse(crew.agents[1].tools)

    @patch("ddgs.DDGS")
    def test_search_returns_source_urls(self, ddgs):
        ddgs.return_value.text.return_value = [
            {"title": "Example", "href": "https://example.org", "body": "Snippet"}
        ]
        self.assertEqual(json.loads(main.search_web("topic"))[0]["href"], "https://example.org")
        ddgs.assert_called_once_with(timeout=10)
        ddgs.return_value.text.assert_called_once_with("topic", max_results=5)


if __name__ == "__main__":
    unittest.main()
