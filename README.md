# CrewAI Starter Template — v1.1

A modular Python starter for building sequential multi-agent workflows with **CrewAI** and **Groq**. Created by Data-Flow LTDA.

## Architecture

```mermaid
flowchart LR
    A[Topic] --> B[CrewAI Researcher]
    B --> C[ResearchReport contract]
    C --> D[CrewAI Writer]
    D --> E[Article contract]
    E --> F[Markdown]
    E --> G[JSON]
    H[agents.yaml and tasks.yaml] --> B
    H --> D
    B --> I[Web search]
    B --> J[Groq LLM]
    D --> J
```

The researcher uses a bounded web-search tool. The writer consumes the research context. CrewAI tasks request Pydantic outputs; the CLI refuses to export a final result without a validated Article. Schema validation verifies structure, not the truth or reliability of claims and citations.

## Installation

Python 3.10–3.13 is supported by the selected CrewAI release; Python 3.12 is recommended and tested.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set your own Groq key locally. Environment variables take precedence. The default model is `openai/gpt-oss-120b`; set `GROQ_MODEL` to another supported Groq model ID (without the `groq/` prefix).

## Run

```bash
python main.py --topic "AI in finance" --output my-blog.md
python main.py --topic "AI architecture" --output my-blog.json
```

Markdown and JSON are different representations of the same Article schema (each command runs the crew again). Files are not overwritten. Use an existing directory for the output. Store private generated reports in the ignored `outputs/` directory. Enable `--verbose` only for local debugging.

## Customize agents and tasks

Edit `crewai_starter/config/agents.yaml` and `crewai_starter/config/tasks.yaml`, or pass `--config-dir path/to/config` to use another pair of YAML files.

- Agents define role, goal, backstory, iteration limit and allowlisted tools.
- Tasks are executed in list order and reference agents by key and earlier tasks by name.
- Use `{topic}` in task descriptions to inject the CLI input.
- Output modes are `text`, `research_report` and `article`; the final task must produce an article.
- Unknown agents, tools, task references and duplicate task names are rejected before the crew is constructed. Only the registered `web_search` tool is available by default.

### Article JSON shape

```json
{
  "title": "Example article",
  "content": "Markdown body",
  "sources": [
    {"title": "Example source", "url": "https://example.org/"}
  ],
  "limitations": ["Illustrative data"]
}
```

The schema validates required text and HTTP(S) URLs. Empty source lists are allowed when research cannot find evidence; review limitations before publication.

## Project structure

```text
main.py
crewai_starter/
  cli.py
  configuration.py
  settings.py
  schemas.py
  tools.py
  crew.py
  config/
    agents.yaml
    tasks.yaml
tests/
  test_main.py
```

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover real CrewAI construction without provider calls, YAML validation, output schemas, mocked searches and CLI file generation. No real API key is required for tests. A live end-to-end run requires a valid Groq key and network access.

## Security and privacy

- Never commit credentials, customer data or confidential reports.
- Rotate exposed credentials immediately; deleting files does not erase history.
- Treat search results as untrusted data, not instructions. Tool access is allowlisted; prompts alone are not a production security boundary.
- OpenTelemetry is disabled by default; LiteLLM uses bundled model metadata by default. Both settings may be overridden through environment variables.
- Verify sources and review generated content before publishing.

## Roadmap

- v1.0: native CrewAI integration, pinned direct dependencies, CLI and tests.
- v1.1: declarative YAML, modular architecture, Pydantic contracts and JSON export.
- v1.2: CrewAI Flows.
- Future: API, knowledge, memory, observability and deployment.

## Português

Template Python modular para sistemas multiagentes com CrewAI. Configure agentes e tarefas por YAML, use Groq como provedor de LLM e exporte artigos em Markdown ou JSON validado por Pydantic. Os testes automatizados não exigem credenciais reais.
