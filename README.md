# CrewAI Starter Template — v1.4

A modular Python starter for building multi-agent workflows with deterministic routing using **CrewAI** and **Groq**. Created by Data-Flow LTDA.

## Architecture

```mermaid
flowchart TD
    A[CLI or Python] --> B[Initialize typed Flow state]
    R[FastAPI REST] --> S[Shared Article Service]
    M[MCP stdio] --> S
    S --> B
    B --> K[Opt-in local RAG]
    K --> Q[Qdrant sparse index]
    K --> U[DuckDB chunk metadata]
    B --> N[Opt-in session memory]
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

Python 3.11–3.13 is required for the v1.4 dependency set; Python 3.12 is recommended and tested.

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

## REST API (FastAPI)

The API binds only to loopback by default. Generate a separate local service key:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Set `STARTER_API_KEY` in your local `.env` (at least 32 characters). Do not reuse your Groq key. Start the API from the repository root:

```bash
python -m uvicorn crewai_starter.api:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/docs for Swagger/OpenAPI. Use **Authorize** with the local service key.

| Endpoint | Method | Description |
|---|---|---|
| /health | GET | Process liveness only (no provider call) |
| /v1/articles | POST | Run the CrewAI Flow and return the Article JSON contract |
| /docs | GET | Interactive API documentation |

For a shell client, set/export the same service key in its environment (the server's .env is not automatically loaded into the shell):

```bash
curl -X POST http://127.0.0.1:8000/v1/articles \
  -H "X-API-Key: $STARTER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"topic":"Agentic AI","max_attempts":2,"require_sources":true}'
```

Requests accept a topic (1–500 characters), 1–3 generation attempts, optional source-presence and local knowledge policies, and an optional memory session token. Clients cannot select local files, tools, prompts or model configuration. Invalid requests return 422, missing/invalid service keys 401, unconfigured service 503, busy 429, and Flow failures 502. Errors do not include raw provider exceptions.

## MCP server (local stdio)

The server uses the official MCP Python SDK v1.x pinned for compatibility with CrewAI. It exposes the generation tool, `generate_article`, with the same input and Article output schemas as REST, plus two memory-session lifecycle tools.

From the repository root, launch the server:

```bash
python -m crewai_starter.mcp_server
```

This starts a stdio protocol subprocess, **not** an HTTP endpoint. A compatible local MCP host should launch it with the project virtual environment's Python and the repository as its working directory. Supply the Groq key via the server's local .env or the host's secret environment settings; do not put real keys in shared client configuration.

The following Python SDK client demonstrates discovery without calling the LLM:

```python
import asyncio
import sys
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "crewai_starter.mcp_server"],
        cwd=str(Path.cwd()),
    )
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            tools = await session.list_tools()
            print([tool.name for tool in tools.tools])

asyncio.run(main())
```

Invoke `generate_article` through the host only when a generation is intended; it uses the configured LLM and may incur costs. MCP returns structured JSON. Its dedicated process sends logs to stderr and reserves stdout for JSON-RPC. It does not expose a remote MCP endpoint.

REST and MCP share the same service and Flow. Each process limits concurrent generation to one call; that is not a distributed rate limiter. Keep both interfaces local/trusted. A public deployment would require TLS, stronger authentication/authorization, request and cost quotas, monitoring, and durable job handling.

## Local knowledge and RAG

The opt-in knowledge adapter builds a small **Qdrant local in-memory sparse vector index** and a **DuckDB in-memory metadata table** per generation. It uses normalized hashed token counts (lexical similarity), not a semantic neural embedding model, so it requires no embedding API or model downloads. CrewAI receives the top matching evidence through task inputs, and local citations are checked against the actual retrieved document/chunk IDs.

To try it, create the ignored local knowledge directory and copy the synthetic reference:

```bash
mkdir knowledge
cp examples/knowledge/architecture.md knowledge/
python main.py --topic "CrewAI workflow agents" --output my-blog.json --use-knowledge --require-sources
```

On Windows, use `Copy-Item examples/knowledge/architecture.md knowledge/`. The operator can configure `STARTER_KNOWLEDGE_DIR` in .env; remote callers cannot choose file paths. The loader reads only direct, non-hidden UTF-8 .md and .txt files, excludes symlinks, and rejects corpora exceeding 32 files, 64 KiB per file or 256 chunks. Chunks are up to 800 characters with 100-character overlap. At most four matching excerpts are sent to the crew. The index is recreated on each execution; no vector data is persisted.

REST and MCP generation accept `"use_knowledge": true`. Local citations are separate from HTTP sources, for example:

```json
{
  "document": "architecture.md",
  "chunk_id": "0123456789abcdef0123456789abcdef"
}
```

This is an illustrative chunk ID. Actual citations are derived from document content. The final Article has an additive `knowledge_sources` field; hallucinated local citations are rejected and may trigger the Flow's bounded retry.

## Opt-in session memory

Without a session token, generation remains stateless. Authenticated API clients can create a session:

| Endpoint | Method | Description |
|---|---|---|
| /v1/memory/sessions | POST | Return an opaque memory_session token (201) |
| /v1/memory/sessions/forget | POST | Forget a session using its token in the request body |

Pass the returned token as `"memory_session": "<token>"` in an article request. The MCP server provides `create_memory_session` and `forget_memory_session` tools with equivalent contracts. Keep tokens private. Unknown, expired or forgotten tokens are rejected (HTTP 404).

Memory stores up to the last five successful generation notes while a session is active (bounded topic, title and up to 500 content characters) in process memory. Sessions have a one-hour lifetime and a 64-session capacity; expired entries are pruned on access. Memory is not persisted, is lost on restart, and is not shared between separate REST or MCP processes or workers. A deleted session cannot be read again. If a session is forgotten or expires while a generation is running, the result is not saved to session memory. Previous notes are sent as unverified context, never as independent citations.

### Local-context privacy

Enabling knowledge or using a memory session disables public web tools, including for an empty session. In this mode, `--require-sources` or `require_sources: true` requires a verified local knowledge citation, not a URL or memory note. Combine memory with knowledge when sources are required.

**Local retrieval and memory do not mean local inference.** Retrieved excerpts, filenames, prior notes and the topic are still sent to the configured Groq LLM. Use only data authorized for that provider. Do not use real sensitive customer data or credentials. The knowledge directory is shared among authorized users of a trusted local process, not tenant-isolated. Prompts are not a production security boundary. This release uses explicit application-level knowledge and memory adapters with native CrewAI agents and Flows; it does not enable CrewAI's default native Knowledge/Memory storage or remote embedding providers.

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
  service.py
  knowledge.py
  retrieval.py
  memory.py
  api.py
  mcp_server.py
  config/
    agents.yaml
    tasks.yaml
tests/
  test_main.py
  test_flow.py
  test_service.py
  test_api.py
  test_mcp.py
  test_knowledge_memory.py
```

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover real CrewAI construction and native Flow routing without provider calls, YAML validation, output schemas, mocked searches, bounded retries, terminal failures, CLI, HTTP authentication/contract handling and real MCP stdio protocol integration. API and MCP tests simulate the generation boundary. No real API key is required for tests. A live end-to-end run requires a valid Groq key and network access.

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
- v1.3: authenticated local FastAPI, MCP stdio and a shared generation service.
- v1.4: local lexical-vector RAG, grounded chunk citations, opt-in session memory.
- Future: semantic embeddings, persistent retrieval, observability and deployment.

## Português

Template Python modular para sistemas multiagentes com CrewAI. Configure agentes e tarefas por YAML, use Groq como provedor de LLM e exporte artigos em Markdown ou JSON validado por Pydantic. CrewAI Flows coordena o fluxo, mantém estado em memória e controla tentativas limitadas. A v1.4 adiciona RAG lexical vetorial local com Qdrant e DuckDB, citações por fragmento e memória optativa por sessão, mantendo a API REST e o MCP local. Os testes automatizados não exigem credenciais reais.
