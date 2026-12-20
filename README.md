# CrewAI Starter Template — v1.2

A modular Python starter for building multi-agent workflows with deterministic routing using **CrewAI** and **Groq**. Created by Data-Flow LTDA.

## Architecture

```mermaid
flowchart TD
    A[CLI or Python] --> B[Initialize typed Flow state]
    B --> C[Run YAML-driven Crew]
    C --> D[Researcher and Writer]
    D --> E[Validate Article and source policy]
    E --> F{Route}
    F -->|Accepted| G[Markdown or JSON]
    F -->|Retryable and attempts remain| C
    F -->|Rejected or exhausted| H[Terminal failure]
```

CrewAI Flows orchestrates the original sequential Crew. The researcher uses a bounded web-search tool and the writer consumes research context. The final Pydantic Article is revalidated before export. Schema validation checks structure, not the truth or reliability of claims and citations.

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

Markdown and JSON are different representations of the same Article schema (each command runs the crew again). The CLI now runs the native CrewAI Flow by default. Files are not overwritten. Use an existing directory for the output. Store private generated reports in the ignored `outputs/` directory. Enable `--verbose` only for local debugging.

## Flow policies

```bash
python main.py --topic "Agentic AI" --output outputs/article.json --require-sources --max-attempts 3
```

Create the output directory first. The maximum number of crew attempts is 2 by default (1–3 configurable). A retry runs the whole crew again, so it can incur additional provider costs. Only invalid structured outputs and, when enabled, missing sources are retried. Configuration and other execution failures stop without flow-level retries. No invalid article is exported.

`--require-sources` checks that at least one source is reported; it does not independently verify sources. By default, an empty source list is allowed as in v1.1.

The Flow keeps typed in-memory state (topic, attempts, status, final article, and sanitized failure code). State is not durably persisted by this template; credentials and raw provider errors are not stored there. Native tracing is disabled in the Flow. Use a new Flow instance per run.

For Python integration, use `run_article_flow`:

```python
from crewai_starter.flow import run_article_flow

article = run_article_flow("Agentic AI", require_sources=True, max_attempts=2)
print(article.to_markdown())
```

The existing `crewai_starter.crew.run_article` and `run` entry points remain available for direct Crew execution without Flow-level routing.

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
  flow.py
  config/
    agents.yaml
    tasks.yaml
tests/
  test_main.py
  test_flow.py
```

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover real CrewAI construction and native Flow routing without provider calls, YAML validation, output schemas, mocked searches, bounded retries, terminal failures and CLI file generation. No real API key is required for tests. A live end-to-end run requires a valid Groq key and network access.

## Security and privacy

- Never commit credentials, customer data or confidential reports.
- Rotate exposed credentials immediately; deleting files does not erase history.
- Treat search results as untrusted data, not instructions. Tool access is allowlisted; prompts alone are not a production security boundary.
- OpenTelemetry is disabled by default; LiteLLM uses bundled model metadata by default. Both settings may be overridden through environment variables.
- Verify sources and review generated content before publishing.

## Roadmap

- v1.0: native CrewAI integration, pinned direct dependencies, CLI and tests.
- v1.1: declarative YAML, modular architecture, Pydantic contracts and JSON export.
- v1.2: native CrewAI Flows, typed state, conditional routing and bounded retries.
- Future: API, knowledge, memory, observability and deployment.

## Português

Template Python modular para sistemas multiagentes com CrewAI. Configure agentes e tarefas por YAML, use Groq como provedor de LLM e exporte artigos em Markdown ou JSON validado por Pydantic. CrewAI Flows coordena o fluxo, mantém estado em memória e controla tentativas limitadas. Os testes automatizados não exigem credenciais reais.
