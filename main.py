"""CrewAI Starter Template entry point."""
from crewai_starter.cli import main
from crewai_starter.crew import build_crew, run, run_article
from crewai_starter.flow import run_article_flow
from crewai_starter.settings import ConfigurationError, Settings, DEFAULT_MODEL
from crewai_starter.tools import search_web

if __name__ == "__main__":
    raise SystemExit(main())
