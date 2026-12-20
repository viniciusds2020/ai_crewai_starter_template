import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from pydantic import ValidationError
import yaml

from crewai_starter import cli, crew, settings, tools
from crewai_starter.configuration import DEFAULT_CONFIG_DIR, load_definition
from crewai_starter.schemas import Article, ResearchReport


def sample_article():
    return Article(title="AI architecture", content="Example text.",
                   sources=[{"title": "Example", "url": "https://example.org"}],
                   limitations=["Synthetic fixture."])


class SettingsTests(unittest.TestCase):
    @patch("crewai_starter.settings.load_dotenv")
    def test_missing_key(self, _):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(settings.ConfigurationError):
                settings.Settings.from_env()

    @patch("crewai_starter.settings.load_dotenv")
    def test_default_model_and_no_key_in_repr(self, _):
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake-token"}, clear=True):
            config = settings.Settings.from_env()
        self.assertEqual(config.model, settings.DEFAULT_MODEL)
        self.assertNotIn("fake-token", repr(config))

    @patch("crewai_starter.settings.load_dotenv")
    def test_custom_model(self, _):
        with patch.dict(os.environ, {"GROQ_API_KEY": "fake", "GROQ_MODEL": "llama-3.3-70b-versatile"}, clear=True):
            self.assertEqual(settings.Settings.from_env().model, "llama-3.3-70b-versatile")

    def test_blank_topic(self):
        with self.assertRaises(settings.ConfigurationError):
            crew.build_crew(" ")


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        definition = load_definition()
        self.assertEqual(list(definition.agents), ["researcher", "writer"])
        self.assertEqual(definition.tasks[1].context, ["research"])

    def custom_config(self, change):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            agents = yaml.safe_load((DEFAULT_CONFIG_DIR / "agents.yaml").read_text())
            tasks = yaml.safe_load((DEFAULT_CONFIG_DIR / "tasks.yaml").read_text())
            change(agents, tasks)
            (directory / "agents.yaml").write_text(yaml.safe_dump(agents))
            (directory / "tasks.yaml").write_text(yaml.safe_dump(tasks))
            return load_definition(directory)

    def test_custom_role(self):
        definition = self.custom_config(lambda agents, _: agents["writer"].update(role="Journalist"))
        self.assertEqual(definition.agents["writer"].role, "Journalist")

    def test_unknown_agent(self):
        with self.assertRaises(settings.ConfigurationError):
            self.custom_config(lambda _, tasks: tasks[0].update(agent="missing"))

    def test_unregistered_tool(self):
        with self.assertRaises(settings.ConfigurationError):
            self.custom_config(lambda agents, _: agents["researcher"].update(tools=["shell"]))

    def test_forward_reference(self):
        with self.assertRaises(settings.ConfigurationError):
            self.custom_config(lambda _, tasks: tasks[0].update(context=["write"]))

    def test_duplicate_task(self):
        with self.assertRaises(settings.ConfigurationError):
            self.custom_config(lambda _, tasks: tasks[1].update(name="research"))

    def test_final_task_requires_article(self):
        with self.assertRaises(settings.ConfigurationError):
            self.custom_config(lambda _, tasks: tasks[1].update(output="text"))

    def test_missing_yaml(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(settings.ConfigurationError):
                load_definition(Path(folder))


class SchemaTests(unittest.TestCase):
    def test_blank_article_rejected(self):
        with self.assertRaises(ValidationError):
            Article(title=" ", content="Valid")

    def test_invalid_source_rejected(self):
        with self.assertRaises(ValidationError):
            Article(title="Example", content="Test", sources=[{"title": "x", "url": "not-a-url"}])

    def test_markdown(self):
        rendered = sample_article().to_markdown()
        self.assertIn("# AI architecture", rendered)
        self.assertIn("https://example.org", rendered)
        self.assertIn("Synthetic fixture.", rendered)

    def test_json_roundtrip(self):
        article = sample_article()
        self.assertEqual(Article.model_validate_json(article.model_dump_json()), article)


class CrewWiringTests(unittest.TestCase):
    def test_real_crewai_construction_without_api_call(self):
        instance = crew.build_crew("AI architecture", settings.Settings(api_key="fake-test-key"))
        self.assertEqual([agent.role for agent in instance.agents], ["Senior Researcher", "Technical Writer"])
        self.assertEqual(instance.tasks[1].context, [instance.tasks[0]])
        self.assertIs(instance.tasks[0].output_pydantic, ResearchReport)
        self.assertIs(instance.tasks[1].output_pydantic, Article)
        self.assertEqual(len(instance.agents[0].tools), 1)
        self.assertFalse(instance.agents[1].tools)

    @patch("crewai_starter.crew.build_crew")
    def test_invalid_final_output_rejected(self, build):
        build.return_value.kickoff.return_value = Mock(pydantic=None)
        with self.assertRaises(RuntimeError):
            crew.run_article("AI")

    @patch("crewai_starter.crew.build_crew")
    def test_valid_final_output(self, build):
        build.return_value.kickoff.return_value = Mock(pydantic=sample_article())
        self.assertEqual(crew.run_article("AI"), sample_article())
        build.return_value.kickoff.assert_called_once_with(inputs={
            "topic": "AI", "context_mode": "public web", "knowledge_context": "[]", "memory_context": "[]",
        })

    @patch("crewai_starter.crew.run_article")
    def test_legacy_run_returns_markdown(self, run):
        run.return_value = sample_article()
        self.assertIn("# AI architecture", crew.run("AI"))

    @patch("ddgs.DDGS")
    def test_search_returns_sources(self, ddgs):
        ddgs.return_value.text.return_value = [{"title": "Example", "href": "https://example.org", "body": "Snippet"}]
        self.assertEqual(json.loads(tools.search_web("topic"))[0]["href"], "https://example.org")
        ddgs.assert_called_once_with(timeout=10)
        ddgs.return_value.text.assert_called_once_with("topic", max_results=5)


class CLITests(unittest.TestCase):
    @patch("crewai_starter.cli.run_article_flow")
    def test_writes_markdown(self, run):
        run.return_value = sample_article()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.md"
            self.assertEqual(cli.main(["--topic", "AI architecture", "--output", str(path)]), 0)
            self.assertIn("# AI architecture", path.read_text())

    @patch("crewai_starter.cli.run_article_flow")
    def test_writes_json_and_passes_config(self, run):
        run.return_value = sample_article()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.json"
            self.assertEqual(cli.main(["--topic", "AI", "--output", str(path), "--config-dir", folder]), 0)
            self.assertEqual(Article.model_validate_json(path.read_text()), sample_article())
            run.assert_called_once_with("AI", verbose=False, config_dir=Path(folder),
                                        max_attempts=2, require_sources=False)

    @patch("crewai_starter.cli.run_article_flow")
    def test_existing_output_protected(self, run):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.md"
            path.write_text("keep")
            with self.assertRaises(SystemExit) as exc:
                cli.main(["--output", str(path)])
            self.assertEqual(exc.exception.code, 2)
            self.assertEqual(path.read_text(), "keep")
            run.assert_not_called()

    @patch("crewai_starter.cli.run_article_flow", side_effect=settings.ConfigurationError("Missing key"))
    def test_configuration_failure(self, _):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.md"
            self.assertEqual(cli.main(["--output", str(path)]), 2)
            self.assertFalse(path.exists())

    @patch("crewai_starter.cli.run_article_flow", side_effect=RuntimeError("Invalid output"))
    def test_execution_failure(self, _):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "article.json"
            self.assertEqual(cli.main(["--output", str(path)]), 1)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
