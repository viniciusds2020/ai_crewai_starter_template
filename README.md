# CrewAI Starter Template — v2.1

A modular Python starter for building multi-agent workflows with deterministic routing using **CrewAI** and **Groq**. Created by Data-Flow LTDA.

## Architecture

```mermaid
flowchart TD
    A[CLI or Python] --> B[Initialize typed Flow state]
    R[FastAPI REST] --> S[Shared Article Service]
    M[MCP stdio] --> S
    S --> B
    B --> K[Opt-in local RAG]
    K --> J[Profile-aware chunking and BM25 / RRF]
    J --> Q[Qdrant sparse or dense index]
    K --> O[Optional Ollama embeddings]
    K --> U[DuckDB chunk metadata]
    B --> N[Opt-in session memory]
    N --> P[SQLite optional persistence]
    B --> C[Run YAML-driven Crew]
    C --> D[Researcher and Writer]
    B -. metadata traces .-> L[Langfuse self-hosted or Cloud]
    D --> E[Validate Article and source policy]
    E --> F{Route}
    F -->|Accepted| G[Markdown or JSON]
    F -->|Retryable and attempts remain| C
    F -->|Rejected or exhausted| H[Terminal failure]
```

CrewAI Flows orchestrates the original sequential Crew. The researcher uses a bounded web-search tool and the writer consumes research context. The final Pydantic Article is revalidated before export. Schema validation checks structure, not the truth or reliability of claims and citations.

## Installation

Python 3.11–3.13 is required for the v2.1 dependency set; Python 3.12 is recommended and tested.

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

The opt-in knowledge adapter uses **Qdrant local** and **DuckDB chunk metadata**. Lexical mode (default) uses normalized hashed token counts and needs no embedding provider. Semantic mode uses dense cosine vectors from an operator-managed Ollama server. BM25 is an offline term-ranking option, and hybrid mode combines BM25 and dense retrieval using reciprocal rank fusion (RRF). CrewAI receives the top matching evidence through task inputs, and local citations are checked against the actual retrieved document/chunk IDs.

To try it, create the ignored local knowledge directory and copy the synthetic reference:

```bash
mkdir knowledge
cp examples/knowledge/architecture.md knowledge/
python main.py --topic "CrewAI workflow agents" --output my-blog.json --use-knowledge --require-sources
```

On Windows, use `Copy-Item examples/knowledge/architecture.md knowledge/`. The operator can configure `STARTER_KNOWLEDGE_DIR` in .env; remote callers cannot choose file paths. The loader reads direct files and one level of allowlisted profile folders, rejects symlinks, and bounds the corpus to 32 files and 2,048 chunks. The base text limit is 512 KiB per file; PDF/DOCX/SQLite have additional binary and extraction limits. Search sends four excerpts by default. See the profile table below. By default the index is recreated per execution. Set `STARTER_STATE_DIR=state` to persist and reuse Qdrant and DuckDB data; corpus or embedding configuration changes trigger a rebuild. A local file lock serializes index access.

REST and MCP generation accept `"use_knowledge": true` plus optional `knowledge_profile` and `knowledge_strategy` (search, overview or summary). Local citations are separate from HTTP sources, for example:

```json
{
  "document": "architecture.md",
  "chunk_id": "0123456789abcdef0123456789abcdef"
}
```

This is an illustrative chunk ID. Actual citations are derived from source content, location and profile. Returned citation metadata (profile, section and locator) is replaced with the retrieved values, not trusted from the model. IDs have changed from v2.0 and the persistent vector index rebuilds on the first retrieval; existing exported artifacts keep their old IDs. The final Article has an additive `knowledge_sources` field; hallucinated local citations are rejected and may trigger the Flow's bounded retry.

## v2.1 — domain-aware knowledge engineering

Place trusted, curated sources in the matching directory. Root files and the
optional generic folder use the backward-compatible generic strategy.
Classification is explicit (folder), not an LLM classifier. These are sample
profiles, not access-control boundaries.

| Profile | Sources | Chunking policy | Retrieval strategy |
|---|---|---|---|
| generic | TXT, MD, PDF, DOCX | 800 chars, 100 overlap; heading/sentence boundaries | lexical or dense |
| legal | laws, contracts, judgments | title/chapter/section/article/paragraph hierarchy; 1,200/100 | exact article identifier priority + ranking |
| technical | manuals, runbooks | numbered or Markdown sections, 1,200/140 | BM25 for error codes and terms, dense for concepts |
| structured | CSV, JSONL, SQLite snapshots | one complete record with column names, table and row locator | exact terms/BM25 or hybrid; no arbitrary SQL |
| long_document | reports, books | heading hierarchy, 1,600/160 | search, section coverage overview or extractive summary |
| petition | curated legal templates | headings and facts/law/requests sections, 1,400/120 | retrieve comparable template sections, not case facts |
| linkedin / instagram / facebook / x | operator-provided posts | one JSONL record or text post per chunk | per-platform filter, exact terms or semantic similarity |

Text chunks split at heading boundaries and prefer newline/word boundaries.
Long sections split with overlap. Provenance includes relative source path,
section, page (PDF) or row ordinal (structured) and stable content-based ID.
DOCX headings use Word Heading styles; tables are flattened to text. PDF
extraction is text-layer only; no OCR, layout reconstruction, image extraction
or guarantee of correct reading order. Use externally OCR'd text for scanned
documents. Binary source limit: 10 MiB; up to 150 PDF pages, bounded extracted
text and DOCX decompressed size. Only parse operator-trusted documents.

Social JSONL expects one JSON object per line with a text field and optional
id/date/metadata. Text exports use a line containing three hyphens between
posts. No social network scraping, login, API publishing or automatic
platform synchronization. Fields such as author/date are supplied by the
operator and not independently verified.

Structured CSV uses explicit headers; JSONL uses one object per line.
SQLite .sqlite/.db files must be checkpointed standalone snapshots of approved
tables, opened read-only with no model-generated SQL. Views and virtual
tables are excluded. No more than 500 rows per file and 4,000 characters per
record; oversized inputs are rejected, never silently truncated. Export only
the records/columns intended for this knowledge base: all ordinary tables of
an approved snapshot may be indexed. This is retrieval over records, not
a live relational query/aggregation engine. Do not use snippets to infer totals
or statistics over the full database. A row ordinal is a snapshot locator,
not a permanent primary key.

### Retrieval options

```dotenv
# lexical (sparse cosine, backward-compatible), bm25 (local term ranking),
# semantic (Ollama dense embeddings), hybrid (BM25 + dense RRF)
STARTER_RETRIEVAL_MODE=bm25
STARTER_STATE_DIR=state
```

BM25 is calculated in-memory from the selected profile; its path does not
need or update the persisted vector index. Hybrid and semantic modes require
the configured Ollama service. Hybrid uses reciprocal rank fusion with
constant 60. Legal article identifiers are promoted when exact normalized
matches are present; this is not statutory citation validation or a guarantee
of legal applicability. Retrieval scores differ by mode and are not calibrated
probabilities. Source profiles filter candidates but do not authorize users.

### Inspect first, then generate

Copy the synthetic examples under `examples/knowledge/` into `knowledge/`.
The repository ignores that runtime directory. Inspect a legal article
without invoking Groq:

```bash
python -m crewai_starter.inspect_knowledge --topic "Art. 5 autorização" --profile legal
python -m crewai_starter.inspect_knowledge --topic "E104" --profile technical
python -m crewai_starter.inspect_knowledge --topic "A104" --profile structured
python -m crewai_starter.inspect_knowledge --topic "resumo" --profile long_document --strategy summary
```

Search is relevance-based (up to five hits; generation uses four).
Overview ignores relevance and samples representative sections across the
selected corpus (up to five). Summary scans the selected corpus sections,
ranks original sentences by term salience, and returns one extract per section
(up to 20 sections, 500 characters each). Both are extractive coverage
strategies, not complete or factuality-verified document summaries; for more
than 20 sections a deterministic subset is used. For a single-document
summary, curate just that document under long_document. Score zero denotes
coverage selection, not a relevance probability. CrewAI can synthesize a
summary using those excerpts but cannot claim full coverage. The cited excerpt
may be a substring of the original chunk, identified by the original ID.

```bash
python main.py --topic "Resuma os principais achados e limitações" --output resumo.json --use-knowledge --knowledge-profile long_document --knowledge-strategy summary --require-sources
```

FastAPI POST /v1/articles and MCP generate_article use the same request:

```json
{
  "topic": "Explique o artigo 5 da norma fictícia",
  "use_knowledge": true,
  "knowledge_profile": "legal",
  "knowledge_strategy": "search",
  "require_sources": true
}
```

The default output remains the versioned Article contract with additive
citation metadata. Templates are source material, not automated filing or
legal advice. Jurisdiction, version, validity and factual claims need review.
Generated drafts are not professional legal opinions. The application still
sends retrieved text to the configured Groq LLM when generating an article;
inspection alone uses no Groq inference. Use only authorized, non-sensitive
data in your local environment and external AI providers.

## Opt-in session memory

Without a session token, generation remains stateless. Authenticated API clients can create a session:

| Endpoint | Method | Description |
|---|---|---|
| /v1/memory/sessions | POST | Return an opaque memory_session token (201) |
| /v1/memory/sessions/forget | POST | Forget a session using its token in the request body |

Pass the returned token as `"memory_session": "<token>"` in an article request. The MCP server provides `create_memory_session` and `forget_memory_session` tools with equivalent contracts. Keep tokens private. Unknown, expired or forgotten tokens are rejected (HTTP 404).

Memory stores up to the last five successful generation notes while a session is active (bounded topic, title and up to 500 content characters) in process memory by default. Sessions have a one-hour lifetime and a 64-session capacity; expired entries are pruned on access. Set `STARTER_STATE_DIR=state` to persist hashed session IDs and notes in SQLite and share sessions across processes using the same local filesystem. Without it, sessions are lost on restart. A deleted session cannot be read again. If a session is forgotten or expires while a generation is running, the result is not saved to session memory. Previous notes are sent as unverified context, never as independent citations.

### Local-context privacy

Enabling knowledge or using a memory session disables public web tools, including for an empty session. In this mode, `--require-sources` or `require_sources: true` requires a verified local knowledge citation, not a URL or memory note. Combine memory with knowledge when sources are required.

**Local retrieval and memory do not mean local inference.** Retrieved excerpts, filenames, prior notes and the topic are still sent to the configured Groq LLM. Use only data authorized for that provider. Do not use real sensitive customer data or credentials. The knowledge directory is shared among authorized users of a trusted local process, not tenant-isolated. Prompts are not a production security boundary. This release uses explicit application-level knowledge and memory adapters with native CrewAI agents and Flows; it does not enable CrewAI's default native Knowledge/Memory storage or implicitly managed embedding providers. Semantic mode sends document chunks and queries to the configured Ollama endpoint; keep it trusted and local.

## v2.0+ — deployment and observability

### Persistent mode

Set `STARTER_STATE_DIR=state` in .env. This creates `knowledge.duckdb`,
`qdrant/`, and `sessions.sqlite3` when used. Keep the state directory private,
on a local filesystem, and outside the knowledge directory. The index is
fingerprinted by chunk contents and embedding configuration, and rebuilt if
the corpus changes. If you replace model weights without changing the model
identifier, stop all processes and remove the Qdrant and DuckDB index files to
force reindexing (do not remove sessions unless intended). Sensitive source
text and notes are persisted unencrypted; logical deletion/expiry is not
secure erasure. Protect disks, backups, volume access and session tokens.
Single-host persistence is not a distributed database or job queue.

### Semantic embeddings (optional)

Install [Ollama](https://docs.ollama.com/) on a trusted local machine and run:

```bash
ollama pull nomic-embed-text
ollama serve
```

If Ollama is already running, skip the serve command. In .env:

```dotenv
STARTER_RETRIEVAL_MODE=semantic
STARTER_EMBEDDING_URL=http://127.0.0.1:11434
STARTER_EMBEDDING_MODEL=nomic-embed-text
STARTER_STATE_DIR=state
```

Semantic queries are embedded locally by the configured service; document
vectors are cached in persistent mode. The adapter fails closed on malformed
embeddings or a failed embedding request, rather than silently falling back.
Positive cosine scores are ranked, not calibrated confidence; review retrieval
quality on your own corpus. Use `STARTER_RETRIEVAL_MODE=hybrid` for BM25 + dense reciprocal rank fusion.

### Langfuse self-hosted or Cloud (optional)

Use an existing Langfuse instance that supports v4 OTLP ingestion. For a fresh
self-hosted installation follow the official
[Langfuse Docker Compose guide](https://langfuse.com/self-hosting/deployment/docker-compose).
This repository does not duplicate or pin the separate Langfuse infrastructure.
Create a project and API key there, then configure locally:

```dotenv
STARTER_TELEMETRY=true
LANGFUSE_BASE_URL=http://localhost:3000
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
# optionally provide your current provider rates, USD per million tokens
STARTER_INPUT_USD_PER_MTOK=
STARTER_OUTPUT_USD_PER_MTOK=
```

The template sends explicit OTLP HTTP JSON spans to
`/api/public/otel/v1/traces` with the v4 ingestion header.
Traces include flow latency/status, retrieval hit counts, attempt timing,
and CrewAI aggregate token usage when exposed. Estimated cost is calculated
only from operator-supplied rates; it is not provider billing and excludes
unreported usage. Counts/cost are metadata, not individual LLM generation
observations. A JSON execution summary is written to stderr when enabled.
No topic, prompt, document, generated article, memory token or raw provider
error is intentionally exported by this adapter. Export failure is nonfatal;
it is synchronous, with a bounded HTTP timeout, and has no durable retry queue.
Native CrewAI telemetry remains disabled by default. The live Langfuse server
must be validated in your deployment.

### Docker Compose

Copy .env.example to .env and configure both Groq and service API keys.
Create `knowledge/` (see above) before running:

```bash
docker compose up --build -d
curl http://127.0.0.1:8000/health
docker compose logs -f api
```

The API binds to loopback; documents are mounted read-only and a named
volume persists the index and sessions. The container runs as a non-root UID
10001. Ensure knowledge files are readable by that UID. MCP remains a local
stdio process (not exposed as a web endpoint). If Ollama or Langfuse run on
your host, use `http://host.docker.internal:11434` or
`http://host.docker.internal:3000` respectively, and ensure host networking
allows the container to reach these services. Do not publicly expose them.
`docker compose down` preserves the state volume; `down -v` deletes it.
The supplied deployment is a single-host starting point, not a hardened
multi-tenant production architecture.

### Retrieval regression evaluation and CI

```bash
python -m crewai_starter.evaluate
python -m unittest discover -s tests -v
```

The deterministic lexical fixture reports Recall@4, MRR@4 and abstention
accuracy over four synthetic queries. It requires no inference credentials.
It is a small regression check, not a measure of real corpus accuracy or
article factuality. GitHub Actions runs tests, dependency checks, the
evaluation and a Docker build/liveness smoke check on PRs and main pushes.
Real Groq/Ollama/Langfuse integrations require separate live validation.

## Flow policies

```bash
python main.py --topic "Agentic AI" --output outputs/article.json --require-sources --max-attempts 3
```

Create the output directory first. The maximum number of crew attempts is 2 by default (1–3 configurable). A retry runs the whole crew again, so it can incur additional provider costs. Only invalid structured outputs and, when enabled, missing sources are retried. Configuration and other execution failures stop without flow-level retries. No invalid article is exported.

`--require-sources` checks that at least one source is reported; it does not independently verify sources. By default, an empty source list is allowed as in v1.1.

The Flow keeps typed in-memory state (topic, attempts, status, final article, and sanitized failure code). State is not durably persisted by this template; credentials and raw provider errors are not stored there. Native CrewAI tracing is disabled in the Flow; the optional application telemetry below exports metadata only. Use a new Flow instance per run.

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
  chunking.py
  inspect_knowledge.py
  retrieval.py
  memory.py
  storage.py
  embeddings.py
  observability.py
  evaluate.py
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
  test_v2.py
  test_v21.py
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
- v2.0: optional persistent index and sessions, semantic retrieval via Ollama, metadata-only Langfuse tracing, Docker Compose and CI.
- v2.1: domain-aware document/record chunking, PDF/DOCX, read-only structured snapshots, BM25/hybrid search, extractive summaries and provenance.
- Future: learned reranking, OCR/layout extraction, live database connectors, distributed jobs and authorization, larger benchmark datasets and production load testing.

## Português

Template Python modular para sistemas multiagentes com CrewAI. Configure agentes e tarefas por YAML, use Groq como provedor de LLM e exporte artigos em Markdown ou JSON validado por Pydantic. CrewAI Flows coordena o fluxo, mantém estado em memória e controla tentativas limitadas. A v2.1 adiciona estratégias de chunking e recuperação por domínio, BM25 e busca híbrida, resumos extrativos, PDF/DOCX e registros estruturados, sobre a persistência e observabilidade da v2.0. Mantém CrewAI, FastAPI e MCP. Os testes automatizados não exigem credenciais reais.
