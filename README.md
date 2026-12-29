# Data-Flow Enterprise Agentic AI Platform — V6.0

A modular, governed Python platform for native **CrewAI** agents, knowledge,
deterministic workflows and digital workforce operations. Created by
Data-Flow LTDA. Groq and private Ollama remain available in enforced mode;
the existing OpenAI route remains limited to local mode.

## V6.0 — Autonomous Enterprise Platform

Opt-in bounded pilot admission for exact saved native workflow versions, pinned
to published sandbox evidence and independent supervisor acknowledgment. Human
operational attestations, independent authorization, expiry and execution caps;
existing process queue and approvals remain authoritative. Read the
[pilot onboarding and acceptance manual](docs/enterprise-pilot.md).
Not a production or high-availability certification.

## V5.9 — Process Intelligence

[Observed process metrics and governed improvement proposals](docs/process-intelligence.md).

## V5.8 — Multi-Agent Supervisor

[Advisory specialist review and independent acknowledgment](docs/multi-agent-supervisor.md).

## V5.7 — Automation Sandbox

[Synthetic scenarios, coverage and reviewed publication](docs/automation-sandbox.md).

## V5.6 — Integration Studio

Private versioned connector mappings, typed flat field bindings, local dry-run
with exact input/configuration binding and explicit admission to the existing
separate-review integration queue. Adds fixed-host Slack Incoming Webhook
support alongside Gmail/Outlook drafts, Teams, HubSpot and Odoo aggregate reads.
No model calls, arbitrary URLs or autonomous external workflow execution.
See [manual](docs/integration-studio.md).

## V5.5 — Conversational Automation Studio

Opt-in private, revisioned design conversations: clarify a bounded process,
append or replace the description, compare the latest changes, confirm inputs,
outputs, exceptions and constraints, and explicitly compile operational bindings
into an unsaved native workflow draft. Optional CrewAI planning is metered,
bound to the exact conversation revision, and requires approval before adoption.
No autonomous execution or automatic publication. See the
[conversation studio manual](docs/conversation-studio.md) and
[roadmap to V6.0](docs/roadmap-v6.md).

## V5.4 — AI Workflow Designer

Describe a business automation in Portuguese or English. The opt-in designer
offers deterministic proposals without model calls and optional metered native
CrewAI planning. Review AI proposals explicitly, bind real typed operational
records, validate the native graph, and open the existing editor as an unsaved
draft. Supports one rule, a conditional branch, one optional advisory agent
and human approval. Does not execute, publish, schedule or wire integrations
from natural language. See [manual de uso](docs/workflow-designer.md).

## V5.3 — Knowledge Studio

Opt-in governed document catalogue, native chunk inspection, parent-child
preview, retrieval evaluation and versioned text ingestion over explicitly
pre-authorized tenant slots. Publications are operator-granted, explicit and
visible to the same native CrewAI RAG pipeline. No filesystem writes, model
calls during diagnostics, external embeddings or automatic policy changes.
See [manual](docs/knowledge-studio.md).

## V5.2 — Agent Studio

Opt-in private, versioned agent configurations with native CrewAI research and
writing crews, literal client objectives, a metered playground and explicit
publication. Published versions can be pinned in a Service Studio workflow.
No arbitrary tools, external actions, model credentials or new execution
runtime. See [manual](docs/agent-studio.md).

## V5.1 — Service Studio

Create reusable business services from the governed portal without JSON or Python:
deterministic, specialist-agent (with document intake), and hybrid presets.
Validate the native graph, save a version, open the existing workflow editor,
and explicitly run it. The service list includes existing saved workflows and
Marketplace installations. There is no new engine, schema migration, automatic
model call or natural-language workflow generation. See [manual de uso](docs/service-studio.md).

## V5.0 — Enterprise Command Center

Jarvis remains the native mission coordinator. The optional enterprise layer
adds a tenant executive dashboard, identity-filtered capability catalogue,
operator-only portfolio CLI, internal contract references, explicit pilot
attestations, existing commercial and operational metrics, and deterministic
review recommendations. No new model calls or autonomous remediation.
See the [platform architecture and pilot guide](docs/enterprise-platform.md).

| Layer | Modules |
| --- | --- |
| Agent execution | Native CrewAI, Jarvis, routing, approvals |
| Knowledge | Hybrid RAG, structured data, GraphRAG, multimodal, Agentic RAG |
| Orchestration | Flows, queues, processes, schedules, marketplace |
| Trust | Tenant policy, ACL, audit, IAM, integration approvals |
| Commercial | Plans, quotas, billing statements, LLMOps |
| Reliability | Preflight, observes SLOs, incidents and notification outbox |
| Management | Command center, tenant dashboards and operator portfolio |

V5.0 is a reference platform for staged pilots. Production deployment,
external notifications, load and acceptance tests must be validated in the
target environment; it does not claim high availability or legal compliance.


## v3.5 — Digital Workforce (Jarvis)

Jarvis coordinates typed missions across seven specialist roles, with explicit
mission approval, atomic delegation into existing CrewAI agent jobs or
deterministic processes, and persistent owner-scoped status. The actual
specialist crews retain knowledge citations and human job approval.
See [workforce guide](docs/workforce.md) and the /workforce console.

## v3.4 — Multi-Tenant SaaS Platform

Opt-in enforced tenant plans, per-tenant admission and automation quotas,
job-worker model budget gates, and tenant-scoped aggregate UTC usage and
observed-cost reporting. See [SaaS configuration and production boundaries](docs/saas.md).

## v3.3 — Business Process Orchestration

Persistent, bounded process graphs connect native CrewAI deterministic flows,
conditional routing, explicit human approval checkpoints, and existing governed
agent jobs. A dedicated worker resumes durable state; agent job admission and
process advancement share a SQLite transaction. See [process API, examples and
deployment boundaries](docs/processes.md).

## v3.2 — Scheduling, Webhooks & Connectors

Opt-in persistent, deterministic automation triggers: finite one-time or interval
schedules, authenticated idempotent JSON webhook and bounded CSV input connector.
A separate worker executes the existing native CrewAI Flow and persists results.
See [trigger setup, API and operational boundaries](docs/triggers.md).

## v3.1 — CrewAI Flows & Automation Engine

Run deterministic document intake, invoice reconciliation and lead triage
with native CrewAI Flows, without an LLM. An optional explicit hybrid request
queues a separate approved-template agent job when review is needed.

See [Automation Engine: CLI, REST, MCP, governance and limitations](docs/automation.md).

## Architecture

```mermaid
flowchart TD
    A[CLI or Python] --> B[Initialize typed Flow state]
    R[FastAPI REST] --> S[Shared Article Service]
    M[MCP stdio] --> S
    S --> GOV[Opt-in identity + RBAC + ACL + audit]
    GOV --> B
    R --> SD[Structured data service]
    M --> SD
    SD --> CAT[Approved catalog and tool-free SQL planner]
    CAT --> AST[SQLGlot SELECT policy]
    AST --> SNAP[Isolated DuckDB snapshot]
    B --> R2[Optional knowledge router]
    R2 --> K[Opt-in local RAG]
    R2 --> AG[Optional bounded agentic planner]
    AG --> K
    K --> CV[Evidence coverage and one alternative retrieval]
    CV -->|Covered| B
    CV -->|Missing evidence| H
    CORP[Approved enterprise sources] --> ES[Operator-only read-only sync]
    ES --> ESn[Atomic enterprise snapshot]
    ESn --> K
    MEDIA[Approved PDF, image and table files] --> MS[Operator-only OCR and visual ingestion]
    MS --> MDS[Multimodal text snapshot]
    MDS --> K
    K --> J[Profile-aware semantic or fixed chunks]
    J --> KG[Opt-in typed knowledge graph]
    KG --> GE[Bounded multi-hop evidence]
    GE --> B
    J --> RR[Parent-child and optional reranking]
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

Python 3.11–3.13 is required for the v2.3 dependency set; Python 3.12 is recommended and tested.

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

## v2.2 — advanced retrieval and intelligent routing

All new capabilities are opt-in; ordinary v2.1 requests retain the same
retrieval behavior, output Article contract and authenticated REST/MCP
interfaces. The persisted vector index is automatically rebuilt once to
migrate its metadata schema. Original base chunk IDs remain unchanged with
fixed chunking and with parent-child expansion enabled.

### Automatic domain and strategy routing

Use `knowledge_profile=auto` to select one of the existing ten curated
profiles and the search, overview or summary strategy based on the question.
The operator chooses the classifier:

```dotenv
STARTER_ROUTER_MODE=rules
```

Rules are local, deterministic and recognize Portuguese and English hints.
Tied/unknown domains abstain (all profiles), rather than inventing a
classification. A selected profile with no hits does NOT fall back to
unrelated profiles. An explicitly selected profile bypasses the router, and
an explicitly supplied overview/summary strategy overrides the classifier.
With auto mode, the default search strategy can be changed to summary or
overview when the question requests it. The retrieval backend
(lexical, bm25, semantic or hybrid) is still chosen by the operator.

Alternatively set `STARTER_ROUTER_MODE=crewai`. A native CrewAI sequential
classifier crew has a single tool-free Knowledge Router agent and a typed
Pydantic output limited to profile and strategy. It sees only the question,
not corpus, memory or candidate excerpts, and uses the configured Groq LLM.
Invalid output or provider failure falls back to the offline rules. There
is no path, SQL, command or tool execution supplied by the classifier.
The classifier may incur additional latency and token cost. Classification
is not an authorization boundary; an authorized user can request any
curated profile.

```bash
python -m crewai_starter.inspect_knowledge --topic "Explique o erro E104 do manual" --profile auto --show-route
python -m crewai_starter.inspect_knowledge --topic "Resuma o relatório" --profile auto --show-route
```

With --show-route, the inspection command returns a structured route object
(profile, strategy, method) and hits. Without the flag it retains its
ordinary JSON array. The inspection command is offline with lexical/BM25
and rule routing, but may call Groq or other configured services when
those optional modes are enabled. REST POST /v1/articles and MCP
generate_article accept:

```json
{"topic":"Explique o artigo 5 da lei fictícia", "use_knowledge":true,
 "knowledge_profile":"auto", "require_sources":true}
```

### Semantic sub-chunking and parent-child retrieval

```dotenv
STARTER_CHUNKING_MODE=semantic
STARTER_SEMANTIC_THRESHOLD=0.55
STARTER_PARENT_CHILD=true
STARTER_RETRIEVAL_MODE=hybrid
```

Domain-aware chunks from v2.1 are the parents. Semantic mode embeds
sentence-like source spans via the configured trusted Ollama endpoint;
adjacent spans are grouped until cosine similarity falls below the
threshold or the 480-character child limit would be exceeded. It never
merges across parent boundaries. The threshold is heuristic, not calibrated
across languages or models. An in-process one-corpus cache avoids repeating
segmentation calls for unchanged content and encoder settings; restarting
the process recomputes boundaries. At most 8,192 segments/units are accepted;
structured records and social posts are always atomic. Editing model
weights without changing its identifier requires restarting the process
and rebuilding the vector index. Fixed mode with parent-child enabled
uses deterministic small passages without embeddings.

With parent-child enabled, retrieval indexes child passages, ranks
matches and returns the original parent text plus matched child ID,
locator and excerpt. Children from the same parent are deduplicated
before top-K selection. Citations must reference the retrieved parent
ID; a fabricated or unmatched child citation is rejected. DuckDB stores
the parent/child identifier and locator mapping; Qdrant stores searchable
child vectors. When semantic chunking is enabled without parent-child,
the smaller semantic segments themselves become the cited chunks, with
new IDs. Overview and summary continue using the original domain chunks
for section coverage. The maximum context remains four search hits
(five via inspection), not unlimited parent expansion.

### Second-stage reranking

```dotenv
# none (default), lexical (no network), tei (learned cross-encoder service)
STARTER_RERANK_MODE=lexical
```

First-stage retrieval remains lexical, BM25, dense, or hybrid RRF.
After parent deduplication, rerank at most 20 candidates, using term
coverage, heading matching, phrase matching and original-rank bonus in
local lexical mode. This is a deterministic heuristic, not a learned
cross-encoder. Scores are exposed separately from the original retrieval
score. Exact legal article priority is preserved in both reranking modes.

For learned reranking, run an operator-managed [Hugging Face Text Embeddings
Inference (TEI)](https://huggingface.co/docs/text-embeddings-inference/quick_tour#re-rankers)
service with a supported reranking model (choose a multilingual model and
test on Portuguese queries). Configure:

```dotenv
STARTER_RERANK_MODE=tei
STARTER_RERANK_URL=http://127.0.0.1:8080
```

The adapter sends the query and at most 20 retrieved candidate texts to the
service's /rerank endpoint; validates complete finite scores and candidate
indices; and does not silently substitute heuristic results if TEI fails.
The service/model itself is not bundled in Docker Compose. Long records may
exceed a configured reranker model's context limit; validate your model and
choose suitable inputs. In Docker use host.docker.internal or a trusted
service address if the reranker is outside the application container.

### Privacy, observability and evaluation

Semantic segmentation and dense index rebuilding may send the full approved
corpus to the configured Ollama endpoint even when a profile is selected.
Reranking sends retrieved query/candidates to TEI. Use only trusted endpoints
and authorized sources. The Groq classifier receives the question when enabled
and the existing generation crew receives retrieved context as before.
Route method, selected profile, strategy, child counts, timings and optional
router token usage are logged as metadata in Langfuse when telemetry is enabled.
No source text or question is intentionally included in those custom traces.

Unit/integration tests cover routing, fallback, actual CrewAI classifier
construction, parent/child Qdrant+DuckDB migration, provenance, semantic
boundaries with mocked vectors, and validated mocked reranker responses.
The existing lexical synthetic benchmark remains credential-free even
if advanced modes appear in .env. These checks do not measure real domain
classification or retrieval quality, or validate live Groq/Ollama/TEI.

## v2.3 — structured data knowledge engineering

Structured analytics is a **separate service** from the existing document
RAG and article-generation flow. The v2.1 structured RAG profile remains
available for record retrieval; use this service for exact aggregates and
approved joins rather than asking a language model to calculate from snippets.

### Supported sources

| Source | Adapter | Constraints |
|---|---|---|
| CSV | Python CSV | explicit headers, column allowlist and types |
| Excel .xlsx | openpyxl | one approved sheet, cached values only; no formula execution |
| Parquet | PyArrow | approved columns, bounded rows and decompressed size |
| DuckDB .duckdb | read-only DuckDB connection | approved base table, no views or external access |
| SQLite .sqlite | immutable read-only connection | checkpointed standalone base table snapshot |
| PostgreSQL | optional psycopg client | fixed approved-column SELECT, read-only transaction, timeout |
| SQL Server | optional pyodbc client | fixed approved-column SELECT TOP, timeout, SELECT-only account |
| dbt manifest.json | metadata adapter | descriptions and approved model dependencies only; does not compile/run dbt |

The operator owns the catalog and sources. A request cannot choose a file
path, credentials, database address, schema or source SQL. File sources
must be within the catalog directory, with symlinks and traversal rejected.
Declare table aliases, columns and types explicitly. Catalog metadata may
be inspected without loading source rows; `rows: null` means not read,
not zero. Text-to-SQL planning also receives only metadata, not records.
A validated query materializes only its referenced tables.

### Quick start (no LLM needed)

From the repo root, copy the synthetic fixture to the ignored runtime folder:

```bash
mkdir -p data
cp -a examples/structured/. data/
python -m crewai_starter.query_data --catalog
python -m crewai_starter.query_data --sql "SELECT c.region, SUM(s.amount) AS revenue FROM sales s JOIN customers c ON s.customer_id=c.customer_id GROUP BY c.region ORDER BY revenue DESC"
```

On PowerShell use `New-Item -ItemType Directory -Force data` and
`Copy-Item examples/structured/* data/ -Recurse -Force`. The sample returns
Rio de Janeiro 350.00 and São Paulo 250.00 (synthetic BRL values, not real
business data). Decimal outputs are strings to preserve exact precision.
The output includes canonical SQL, typed columns, rows, truncation flag,
and referenced table provenance with snapshot row counts.

### Configure curated sources

Set `STARTER_DATA_CATALOG=data/catalog.yaml` in your .env. Example catalog:

```yaml
tables:
  - name: vendas
    kind: parquet
    path: vendas.parquet
    columns:
      id: BIGINT
      valor: DECIMAL(18,2)
      data: DATE
  - name: metas
    kind: excel
    path: metas.xlsx
    sheet: Metas
    columns:
      regiao: VARCHAR
      meta: DECIMAL(18,2)
  - name: clientes
    kind: duckdb
    path: warehouse.duckdb
    schema_name: main
    source_table: clientes
    columns:
      id: BIGINT
      regiao: VARCHAR
```

Supported column types are VARCHAR, BIGINT, DOUBLE, BOOLEAN, DATE,
TIMESTAMP (without time zone), and DECIMAL(p,s), p up to 38. Values are
validated before insertion; incompatible or over-precision decimal values
are rejected rather than silently rounded. Empty CSV cells become null.
Excel formula cells may be null if they have no cached result. Nested
values, binary blobs, and oversized cells are rejected.

For dbt metadata, set `dbt_manifest: manifest.json` at catalog root and
`dbt_model: model.project.model_name` on approved tables. The adapter
reads descriptions and lineage edges between approved models only; it
never runs dbt or exposes compiled SQL. Keep manifest and all real data
outside version control. Descriptions are untrusted data for the planner.

### Remote connectors (optional)

Install optional Python clients separately:
```bash
python -m pip install -r requirements-connectors.txt
```

SQL Server also requires a compatible system ODBC driver and driver
manager; the default Docker image does not bundle remote clients/drivers.
Use TLS-verified connections and a dedicated least-privilege account with
SELECT access only to curated tables/views. ApplicationIntent=ReadOnly
is routing intent, not a permissions boundary. Example additions:

```yaml
  - name: pedidos
    kind: postgresql
    connection_env: STARTER_POSTGRES_DSN
    schema_name: public
    source_table: pedidos_aprovados
    columns:
      id: BIGINT
      valor: DECIMAL(18,2)
  - name: inventory
    kind: sqlserver
    connection_env: STARTER_SQLSERVER_DSN
    schema_name: dbo
    source_table: ApprovedInventory
    columns:
      id: BIGINT
      quantity: BIGINT
```

Set the referenced DSN environment variables locally; never pass a DSN in
an API call or commit one. The generated SQL is **never** sent to PostgreSQL
or SQL Server. Fixed SELECT statements read approved identifiers and
reject sources exceeding the snapshot limit; query/connection timeouts
are configured. PostgreSQL uses read-only transactions; SQL Server uses
the dedicated SELECT-only account and rolls back its read transaction.
Cross-source joins operate over independently read snapshots, not a
transactionally consistent distributed snapshot. Remote adapters are
tested with simulated DB-API connections, not live servers.

### CrewAI Text-to-SQL

```bash
python -m crewai_starter.query_data --question "Qual é o faturamento por região?" --table sales --table customers
```

A native CrewAI Structured Data SQL Analyst agent has no tools, no database
access and a typed SQLPlan output. It sees the question and declared schema
metadata. Its proposed SQL is parsed and validated with SQLGlot before
loading any source rows. Only then does the application materialize approved
snapshots and execute the canonicalized SELECT in isolated in-memory DuckDB.
The response contains actual query results, not a model-invented narrative.
Direct SQL does not require Groq credentials.

The initial SQL subset includes projections, filters, aggregates, GROUP BY,
HAVING, ordering, CASE, date operations, simple casts and up to two inner/left
equi-joins with qualified columns. No CTEs, subqueries, unions, windows,
arbitrary functions, DDL/DML, table functions, filesystem/network access,
unapproved columns/tables or multiple statements. The application uses
an AST allowlist rather than blindly running model text. It disables
DuckDB external access, Python replacement scans, extension autoloading
and temp spill and locks configuration. This is defense in depth, not a
certified sandbox; isolate the process and apply infrastructure quotas in
production. The query is capped at 200 result rows (default 100), with a
sentinel row for truncation, a best-effort eight-second DuckDB interruption,
128 MiB configured DuckDB memory and one thread. Source loading is separately
bounded (8 tables, 32 approved columns/table, 10,000 rows/table,
40,000 rows overall, 16 MiB normalized total and 4,096 characters/cell).
Large sources are rejected, never silently sampled. Local files and
decompressed binary inputs also have limits. These are application guardrails,
not a guarantee of process-wide CPU/memory limits.

### FastAPI and MCP

Existing API and MCP methods are unchanged. New authenticated endpoints
(`X-API-Key` as before) and local MCP tools:

| REST | MCP tool |
|---|---|
| GET /v1/data/catalog | get_data_catalog |
| POST /v1/data/query | query_structured_data |

Supply either SQL or a question, not both:

```json
{"question":"Qual é o faturamento por região?",
 "tables":["sales","customers"],"max_rows":100}
```

A caller may restrict available table aliases, but not enlarge the operator
catalog. This is not per-user authorization or multi-tenant isolation.
All authorized users of the local service can see approved data. Use
only approved non-sensitive data, review generated SQL/results, and
provide separate catalogs and access controls for production users.
Langfuse metadata traces include planning duration, snapshot counts and
result counts without intentionally recording queries, SQL, credentials or
rows. The configured Groq service sees schema metadata and the question.
The existing article agent never automatically executes structured SQL.

Docker Compose mounts ./data read-only at /app/data with
STARTER_DATA_CATALOG=/app/data/catalog.yaml. Prepare the directory first.
Developer environment tests include local CSV/Excel/Parquet/DuckDB/SQLite,
SQL guard adversarial cases, REST/MCP and mocked remote drivers/planner.
Live Groq, remote DB integrations and Docker need deployment validation.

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
  routing.py
  advanced_retrieval.py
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
  test_v22.py
```

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover real CrewAI construction and native Flow routing without provider calls, YAML validation, output schemas, mocked searches, bounded retries, terminal failures, CLI, HTTP authentication/contract handling and real MCP stdio protocol integration. API and MCP tests simulate the generation boundary. No real API key is required for tests. A live end-to-end run requires a valid Groq key and network access.

## v2.4 — enterprise knowledge engineering

A curated, read-only ingestion layer for corporate knowledge. The **operator**
selects exact sources, downloads them into an atomic local snapshot, and
enables the same CrewAI RAG pipeline used for local documents. Neither the
article agents nor REST/MCP callers can configure sources or trigger sync.

| Provider | Approved resource | Native authentication |
|---|---|---|
| SharePoint Online | Microsoft Graph modern text site pages (canvasLayout) | Bearer access token |
| Confluence Cloud | One page, storage-format HTML | Bearer or Basic (email + API token) |
| Jira Cloud | One issue, description (ADF), status | Bearer or Basic (email + API token) |
| Azure DevOps | One work item, description and state | Basic (PAT) or Bearer |
| GitHub | One UTF-8 repository file at explicit ref | Bearer token |
| GitLab | One UTF-8 repository file at explicit ref | PRIVATE-TOKEN or Bearer |
| Local | Explicit relative UTF-8 text/code/OpenAPI export | None |

Each resource is operator-allowlisted by alias and identifier. There is no
site crawl, recursive clone, remote pagination, write API, or implicit network
access during retrieval. Only the configured HTTPS API origin is used, with
redirects disabled and bounded response size. HTTPS is not proof a host is
trusted: configure only approved hosts and narrowly scoped read-only credentials.
Token acquisition/refresh is managed outside the template.

### Offline quickstart (no provider credentials)

From the repository root, set these environment variables in your shell or
local .env (PowerShell users can use `$env:NAME = "value"`):

```bash
export STARTER_ENTERPRISE_CONFIG=examples/enterprise/config.yaml
export STARTER_ENTERPRISE_SNAPSHOT=state/enterprise_snapshot.json
python -m crewai_starter.enterprise sync
python -m crewai_starter.enterprise status
python -m crewai_starter.inspect_knowledge --topic "queue saturation" --profile enterprise
python -m crewai_starter.inspect_knowledge --topic "getTicket" --profile api
python -m crewai_starter.inspect_knowledge --topic "classify_ticket" --profile code
```

The local example contains only synthetic content. To generate with CrewAI
and Groq, add a valid Groq key and use:

```bash
python main.py --topic "What is the queue saturation escalation process?" --use-knowledge --knowledge-profile enterprise --require-sources --output incident.json
```

Use a new output filename on repeat runs. For real sources, copy
`examples/enterprise/remote-config.example.yaml` to
`enterprise/config.yaml` and retain only approved resources. Set each token
environment variable in the **sync process** environment. Configure the API
worker and MCP process with only the resulting snapshot path, not remote
connector credentials. Local file paths are relative to the config directory;
symlinks and traversal are rejected.

### Normalization, retrieval and provenance

HTML headings and text, Jira ADF paragraphs, ticket status, and portable
exports are normalized without following embedded web links. Python code
uses AST-discovered top-level function/class boundaries and source line
numbers; other UTF-8 code is treated as text. OpenAPI JSON/YAML extracts
operations, descriptions, parameter names and response codes; it does not
execute operations, resolve references or index examples. Review all
source content for secrets and sensitive data before approving ingestion.

New profiles: `enterprise`, `code`, `api`. They work with explicit and
auto routing, BM25, lexical/dense/hybrid retrieval, parent-child recovery,
reranking and summary strategies. Citations contain provider, alias, original
resource identifier, API URL (where applicable), observed revision or
requested ref and modified timestamp when available. Chunk locators refer to
the normalized text, except for explicit source-line labels in Python code.
Actual retrieved provenance replaces model-supplied metadata. The existing
Qdrant/DuckDB index rebuilds when source content or provenance changes.

### Synchronization and monitoring

- Full refresh of up to 32 explicitly selected resources (combined local and
  enterprise RAG file limit also 32); each normalized document is at most
  512 KiB, snapshot at most 8 MiB, HTTP response at most 2 MiB.
- All resources must succeed before atomically replacing the snapshot; failed
  refresh leaves the previous snapshot intact. No delta sync or background job.
  A successful refresh removes resources no longer in the allowlist.
- Set `STARTER_ENTERPRISE_MAX_AGE_SECONDS` (default 86,400; range 60–2,592,000).
  Missing/invalid/expired enabled snapshots fail closed during knowledge
  retrieval. Blank `STARTER_ENTERPRISE_SNAPSHOT` disables this feature.
- Authenticated REST: `GET /v1/enterprise/status`. MCP:
  `get_enterprise_status` (no input). Both report disabled/ready/expired/
  unavailable, snapshot timestamp and provider/document counts only.
- In Docker Compose, create snapshots on the host using
  `STARTER_ENTERPRISE_SNAPSHOT=enterprise-snapshots/enterprise_snapshot.json`
  and mount the snapshot directory read-only (see compose.yaml). Set
  `STARTER_ENTERPRISE_SNAPSHOT=/app/enterprise-snapshots/enterprise_snapshot.json`
  in the API environment; the file must be readable by container UID 10001.
  For local CLI use the host path instead. No container sync is required.

### Enterprise security boundary and limitations

This is a single-trust-domain starter, **not a production multi-tenant
authorization layer**. Source permissions are not replicated. All users
allowed to query the configured RAG corpus can retrieve approved documents,
regardless of the original provider ACL. Never ingest data unless those
users are authorized and the model/embedding/reranking providers are approved
to process it. Private mode disables web-search tools, but retrieved
excerpts and the question still reach the configured LLM; semantic
embeddings/TEI also receive text when enabled. Prompt-injection defenses are
not a guarantee. No automatic DLP, redaction or revocation propagation.
On permission revocation, disable retrieval immediately, refresh the
allowlist/snapshot, clear old indexes, session memory and generated artifacts
as appropriate, and restart workers before re-enabling. Expiration blocks
retrieval but does not erase stored data.

SharePoint supports modern page text only, not document libraries,
attachments, classic pages or binary Office content. For PDF/DOCX use the
v2.1 local ingestion path. Azure DevOps supports work items, not repo
contents, pipelines or attachments. APIs are validated against simulated
responses; verify your tenant endpoints, scopes and API response shapes in
an approved non-production environment before relying on live sync.

## v2.5 — knowledge graph and GraphRAG

An opt-in, local, lightweight knowledge graph built from the **current**
approved RAG chunks (including the enterprise snapshot). CrewAI remains the
generation orchestrator. No graph database, additional package, credentials,
LLM extraction or remote graph service is required. This is a bounded local
graph-assisted RAG implementation, not a reproduction of Microsoft's
GraphRAG community detection/global-summary pipeline.

### Entity and relationship engineering

The operator curates typed cross-document identities in the original
Markdown/TXT or normalized enterprise text. Example:

```text
KG: service:Checkout | calls | service:Billing
KG: service:Billing | depends_on | database:Ledger
[[database:Ledger]]
```

The first two lines are explicit, directed relationship assertions supported
by their original source chunk. The last is an entity mention, not a
relationship. Put related annotations in separate documents for multi-hop
retrieval. The graph never treats mere co-occurrence as a factual link.

| Entity kinds (examples) | Predicates (examples) |
|---|---|
| service, system, database, endpoint, api | calls, depends_on, uses, implements |
| law, article, policy, document | references, governed_by, supersedes |
| team, person, organization | owned_by, part_of |
| table, dataset, procedure, ticket, error, equipment | produces, consumes, resolves, applies_to |

Full allowlists are in `crewai_starter/graph/index.py`. Unknown predicates
or types are not interpreted as relationships. Normalize identity by kind
and Unicode NFKC/case-folded exact name. Authors must disambiguate names that
refer to different organizations or tenants. Automatic rule extraction
recognizes issue keys, normalized OpenAPI operation headings and normalized
Python symbol headings. Automatic IDs are document-scoped to avoid false
cross-tenant or cross-repository merges. Use explicit typed tags to link
identities across documents. No arbitrary prose relation extraction, external
ontology reconciliation, synonym inference, or LLM-generated triples.

### Offline inspection and graph-assisted retrieval

From the repository root (PowerShell: `$env:STARTER_KNOWLEDGE_DIR = "examples/graph"`):

```bash
export STARTER_KNOWLEDGE_DIR=examples/graph
export STARTER_ENTERPRISE_SNAPSHOT=
python -m crewai_starter.graph --topic "Checkout" --profile enterprise --hops 2
python -m crewai_starter.inspect_knowledge --topic "Checkout" --profile enterprise --strategy graph
python -m crewai_starter.graph.evaluate
```

The example follows Checkout → Billing → Ledger, identifies the original
supporting chunks and retrieves the Ledger maintenance document even though
it does not mention Checkout. The CLI inspection output is portable JSON.

Graph inspection accepts 0–3 hops with optional explicit profile. The
generation strategy `graph` uses two hops. It selects exact entity aliases
from the question, traverses directed edges in either direction for discovery
(preserving the original direction), retrieves supporting relationship
chunks before entity mentions, and fills remaining top-K slots from the
configured existing search mode (lexical/BM25/semantic/hybrid). Graph scores
are heuristic 1/(1+hop), not probabilities or comparable to vector/BM25
scores. Fallback scores retain their original meaning. No graph anchors
means ordinary search for generation; graph-only inspection returns an empty
neighborhood. Explicit GraphRAG selection is required; normal search,
overview, and summary are unchanged. Use a broad profile or no profile for
intentional cross-domain traversal.

```bash
python main.py --topic "What does Checkout depend on?" --use-knowledge --knowledge-profile enterprise --knowledge-strategy graph --require-sources --output graph-answer.json
```

The generation example requires an approved Groq key, as before.
Returned graph hits include `graph_hops` and `graph_reason`. Citations
remain original chunks validated by the Flow, not invented graph references.
Graph relations are claims from documents, not automatically verified facts.
Review conflicting assertions and source freshness.

### REST and MCP

- Authenticated `POST /v1/graph/query` (same service key as other routes).
- MCP stdio tool `query_knowledge_graph` (same local trust boundary).
- Both accept the same typed input and return seed IDs, nodes with original
  citations, directed edge assertions with citations, supporting chunks,
  graph counts, and a truncation indicator:

```json
{"topic":"Checkout","profile":"enterprise","hops":2,"limit":10}
```

For REST/MCP article generation, set `use_knowledge: true` and
`knowledge_strategy: "graph"` on the existing generation request.
Neither graph inspection nor retrieval accepts caller paths, Cypher/SPARQL,
arbitrary tools, or mutation commands. Inspection does not call any LLM.
Graph metadata-only tracing uses the existing Langfuse instrumentation.

### Bounds and security

- Rebuild in memory from current chunks per request; no separate stale graph
  database, no graph migration. Enterprise missing/expired snapshots still
  fail closed. Profile filtering happens **before** graph construction.
- At most 4,096 nodes, 8,192 evidence-backed relation assertions and 16,384
  node/chunk mentions; exceeding these construction limits fails explicitly.
- At most 8 exact seeds, 12 adjacent assertions examined per node, 40 visited
  nodes, 40 returned assertions, 3 hops, 3 node citations per node, and 20
  inspection evidence hits. Queries can be truncated; graph-only responses
  report this. Generation returns at most the usual five source hits.
- Graph traversal is not proof of transitive relationships; distinguish
  observed edges from deductions. The template does not implement a
  production ontology, graph database, ACL mirroring, DLP, or community
  summaries. Preserve the v2.4 single-trust-domain restriction.
- The synthetic benchmark measures only multi-hop document retrieval on a
  tiny curated corpus; it is not an LLM accuracy or production benchmark.

## v2.6 — multimodal knowledge engineering

An opt-in operator-only ingestion pipeline converts approved local media to
textual evidence with source geometry and provenance. CrewAI, Qdrant,
DuckDB, advanced RAG and GraphRAG remain the retrieval/generation platform.
The query process consumes the extracted text snapshot, not original file
binaries. This is **text-mediated multimodal RAG**, not an image embedding
index or live media-upload endpoint.

| Source | Extraction | Provenance |
|---|---|---|
| Native PDF | pypdf text layer | Page number |
| Scanned PDF | Poppler rasterization + Tesseract OCR | Page, block, pixel bounding box, confidence |
| PNG/JPEG/single-frame TIFF | Pillow normalization + Tesseract | Block, original normalized image dimensions and pixel box |
| Ruled native PDF tables (opt-in) | pdfplumber vector layout | Page, table index, row, table bounding box in PDF points |
| CSV/XLSX | CSV/openpyxl | Sheet, physical row, positional values |
| DOCX | Top-level Word tables only | Table index and row |
| Diagram/image/page (optional vision) | local Ollama model description | Image/page and model ID; generated, unverified |
| Curated description | operator-provided caption | Original file identity; operator assertion |

### Install optional ingestion dependencies

The base API/worker/container needs only the normal requirements and a
readable snapshot. The offline table example works without the optional
image/PDF packages. For OCR and optional PDF table extraction, install:

```bash
python -m pip install -r requirements.txt -r requirements-multimodal.txt
# Debian/Ubuntu:
sudo apt-get install tesseract-ocr tesseract-ocr-eng tesseract-ocr-por poppler-utils
tesseract --list-langs
```

On Windows, install Tesseract and Poppler using approved packages and put
their executable directories on your local PATH. Install the Portuguese
language trained data to use `language: por+eng`. Test the binaries locally.
The automated full test job installs the optional libraries, Tesseract ENG,
Poppler and fonts; Portuguese-specific OCR quality is not benchmarked.

### Offline quickstart (no provider credentials)

From the repository root (PowerShell: use `$env:NAME = "value"`):

```bash
export STARTER_MULTIMODAL_CONFIG=examples/multimodal/config.yaml
export STARTER_MULTIMODAL_SNAPSHOT=state/multimodal_snapshot.json
python -m crewai_starter.multimodal sync
python -m crewai_starter.multimodal status
python -m crewai_starter.inspect_knowledge --topic "Queue consumer" --profile table
```

For real media, copy `examples/multimodal/ocr-config.example.yaml` into
`multimodal/config.yaml`, replace all filenames/captions with approved
resources and choose the appropriate profiles. Paths are relative to that
config, symlinks/traversal are rejected; no automatic directory scans.
For example:

```yaml
documents:
  - alias: manual-digitalizado
    file: manual.pdf
    profile: technical
    ocr_mode: auto
    language: por+eng
    pdf_tables: true
  - alias: service-diagram
    file: architecture.png
    profile: diagram
    ocr_mode: auto
    language: eng
    vision: false
    caption: "Reviewed caption describing the diagram."
```

PDF `ocr_mode: auto` uses the native text on pages with at least 30
alphanumeric characters and OCR otherwise; `always` uses OCR in place of
native text; `never` disables OCR. For images auto/always runs OCR unless
disabled. Pages without evidence cause refresh failure rather than silent
omission. For documents with native text plus important embedded images,
use always or enable visual descriptions; auto does not detect every image
or column layout. Optional PDF tables use native ruled layout; image-only
tables are OCR text, not reliably reconstructed cell grids. XLSX formulas
are stored as literal strings, never calculated; the first nonempty row is
context, not a verified schema. Use v2.3 structured snapshots for SQL
aggregates; retrieved rows are not reliable business totals.

### Optional local visual understanding

To describe images and diagrams beyond their labels, start an approved local
Ollama installation with a compatible vision model, set
`STARTER_MULTIMODAL_VISION_MODEL` to its installed ID and
`STARTER_MULTIMODAL_VISION_URL=http://127.0.0.1:11434`, then set
`vision: true` explicitly for selected resources. The integration calls the
Ollama generate endpoint with a reduced JPEG and a fixed prompt. Only
loopback/localhost/host.docker.internal endpoints are permitted, no redirects;
the operator is responsible for ensuring the model actually runs locally
and does not relay to cloud services. Generated descriptions are labeled
unverified and kept separate from extracted text or reviewed captions.
They cannot create Knowledge Graph assertions. Do not treat inferred visual
connections, OCR confidence or model descriptions as verified facts.

### Retrieval and citation integration

New profiles: `multimodal`, `image`, `table`, `diagram`. Domain profiles
such as legal, technical, enterprise and petition are also available.
Use explicit profiles or existing automatic routing. Table rows remain
atomic under parent-child/semantic chunking. Other media blocks can be
split with section-aware boundaries; citations retain their original
block geometry, not a per-word highlight. The `media` citation records
file alias, relative path, source SHA-256, extraction type/method, page,
sheet/table/row and bounding boxes/confidence when available. OCR boxes are
top-left pixel coordinates on the normalized image; PDF table boxes are
top-left PDF points for the entire detected table. Actual retrieved metadata
replaces model-provided citations. Existing Qdrant/DuckDB metadata rebuilds
with the new media column. GraphRAG can retrieve annotated evidence and
ticket identifiers from approved media text; generated vision captions are
excluded from graph extraction.

```bash
python main.py --topic "What is the queue incident status?" --use-knowledge --knowledge-profile table --require-sources --output media-answer.json
```

Generation still requires an approved Groq key. No OCR or vision execution
is triggered by REST/MCP generation or by graph queries.

### REST, MCP and deployment

- Authenticated `GET /v1/multimodal/status` and MCP stdio
  `get_multimodal_status`: disabled/ready/expired/unavailable, timestamp,
  document/unit counts and modality counts. No file paths or data contents
  in status. Only the operator CLI can ingest/synchronize.
- Full refresh is atomic: approved input files are copied into a temporary
  private work directory and removed after extraction; failures preserve the
  prior snapshot. Enabled missing/invalid/expired snapshots fail closed.
  Set `STARTER_MULTIMODAL_MAX_AGE_SECONDS` (default 86,400; range
  60–2,592,000). Blank snapshot setting disables this feature.
- For Docker Compose, create the snapshot on the host under
  `multimodal-snapshots/` and mount it read-only. Set the API environment
  path to `/app/multimodal-snapshots/multimodal_snapshot.json`; make it
  readable only to the approved service user (UID 10001). The base image
  deliberately omits OCR/vision ingestion dependencies. Do not pass source
  media or model credentials into the query worker.
- Limits: 32 combined corpus files, up to 10 MiB source binary per file,
  40 PDF pages, 16 million normalized image pixels, 500 rows and 64 columns
  per table/sheet, 1,024 total extraction units, 512 KiB extracted text per
  document, 8 MiB snapshot and existing global 2,048 chunk limit. OCR and
  render commands have fixed argv, per-command timeouts and no shell.
  Inputs are operator-approved; parser limits are not a full sandbox.

### Limitations and data governance

No audio/video ingestion, image vector embeddings, handwriting benchmark,
advanced layout reconstruction, OCR table reconstruction, DOCX embedded
image extraction, encrypted PDFs or automatic media classification. PDF
text reading order and table detection can be imperfect; verify source
images for material decisions. Native/OCR extraction is tested locally on
synthetic fixtures; the vision HTTP contract is exercised with mock
responses, not a live model. Raw files and output snapshots can be
sensitive. Excerpts still go to the configured generation and optional
embedding/reranking providers. Original source ACLs are not propagated;
the v2.4 single-trust-domain requirement remains. Use isolation for
untrusted parsers, reviewed source allowlists, approved models, appropriate
retention and access controls; clear stale indexes/exports after revocation.

## v2.7 — knowledge governance and ACLs

The optional **enforced** mode adds request-level identity, tenant-scoped
role-based permissions and exact resource ACLs to FastAPI, MCP stdio and
supported CLI operations. It follows a deny-by-default approach: the
operator owns the policy, the caller supplies only its secret credential,
and a resource must be explicitly granted before it is read or used.
The default `local` mode retains the original single-trust-domain behavior
and shared REST key. This is a logical application boundary, not physical
tenant isolation or a production identity provider.

### Roles and exact ACLs

| Role | Allowed operations |
|---|---|
| reader | Knowledge retrieval (search/overview/summary/graph), graph inspection |
| writer | Reader capabilities, deterministic automation and explicitly approved knowledge-only article generation |
| analyst | Deterministic automation, authorized table catalog and validated SELECT; Text-to-SQL only if model processing is allowed |
| operator | Deterministic automation, global snapshot metadata and operator-only enterprise/multimodal synchronization; no knowledge/table access by role alone |
| auditor | Authorization decision counts for own tenant; no knowledge/table access by role alone |

Each authenticated principal belongs to one tenant and may have multiple
roles. Role capabilities are a union; a resource grant must match at least
one of the principal's roles and, if an explicit `principals` list is set,
also match the principal ID. Unlisted resources are denied even to
operators or auditors. Resource names must be canonical, exact identifiers
(no wildcard or caller-chosen paths). Sources are namespaced:

- Local documents: `local/<relative path>`, e.g. `local/legal/manual.pdf`.
  Governed citations use the same local prefix to avoid alias collisions.
- Enterprise documents: `enterprise/<provider>/<alias>.md`.
- Multimodal documents: `multimodal/<alias>.md`.
- Structured tables: the configured catalog alias (case-insensitive).

Policy validation rejects duplicate principals/tenant IDs/key references,
unknown roles/tenants or grant principals, noncanonical document
identifiers, duplicated grants and conflicting classifications for a
resource shared across tenants. It is the operator's responsibility to
review aliases when replacing source files or reusing table identifiers.

### Offline two-tenant quickstart

Use the synthetic example from the repository root. Configure the following
variables in your shell or local .env. Generate distinct random keys locally
using e.g. `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
Never commit or transmit actual keys in support logs. Shell example (use
equivalent PowerShell environment syntax on Windows):

```bash
export STARTER_GOVERNANCE_MODE=enforced
export STARTER_GOVERNANCE_POLICY=examples/governance/policy.yaml
export STARTER_GOVERNANCE_AUDIT=state/governance-audit.sqlite3
export STARTER_KNOWLEDGE_DIR=examples/governance/knowledge
export STARTER_DATA_CATALOG=examples/structured/catalog.yaml
export STARTER_ENTERPRISE_SNAPSHOT=
export STARTER_MULTIMODAL_SNAPSHOT=
export STARTER_PRINCIPAL_ALPHA="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export STARTER_PRINCIPAL_BETA="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export STARTER_PRINCIPAL_AUDITOR="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m crewai_starter.governance validate
export STARTER_GOVERNANCE_CLI_KEY="$STARTER_PRINCIPAL_ALPHA"
python -m crewai_starter.governance identity
python -m crewai_starter.inspect_knowledge --topic Queue
python -m crewai_starter.graph --topic Queue
python -m uvicorn crewai_starter.api:app --host 127.0.0.1 --port 8000
```

In another authorized shell, call the API using the same generated
principal secret, not the legacy `STARTER_API_KEY`:

```bash
curl --fail -H "X-API-Key: $STARTER_PRINCIPAL_ALPHA"   -H "Content-Type: application/json"   -d '{"topic":"Queue","strategy":"graph"}'   http://127.0.0.1:8000/v1/knowledge/query
```

Switching to the Beta key returns only Beta's authorized sources and graph.
For MCP stdio, the launching operator sets
`STARTER_GOVERNANCE_MCP_KEY` to the intended principal key for that
process; model/tool arguments cannot set or override it. Configure a
separate process for each identity, not a shared privileged MCP daemon.

All principal key environment variables in the policy must exist, be
distinct and have between 32 and 512 characters. A missing/invalid policy,
malformed mode, duplicate or missing credentials or unavailable audit DB
fails closed rather than falling back to the local service key.
`validate` checks schema and reports a policy digest/counts; it does not
authenticate or test the keys. Each request loads the policy anew;
revoke grants by atomically replacing the policy. Changes apply to
subsequent requests, not work already authorized or output already
delivered. Rotate environment secrets by securely restarting workers.

### Retrieval and model processing

- Authorization filters local file identifiers before parsing; approved
  enterprise and multimodal snapshot envelopes are loaded/validated then
  authorized documents are selected before chunking, GraphRAG, scoring,
  or model context. Unauthorized graph nodes, edges and counts are not
  constructed. No caller-controlled tenant, roles, source paths, policy
  paths or ACL mutations.
- Structured catalog metadata, dbt lineage, SQL validation/planning and
  snapshot loading use only allowed table aliases. Direct SQL cannot
  reference unauthorized tables. Grants are at **whole-table level**,
  not row-level or column-level security; publish separate curated tables
  for different access domains.
- Enforced mode deliberately uses local BM25, fixed chunking and rule
  routing; disables semantic embeddings, TEI reranking, persistent
  vector caching and Langfuse export. GraphRAG still traverses authorized
  chunks. This avoids stale or shared semantic indexes and unintended
  external processing. The previous advanced modes remain in local mode.
- Gov generation requires the writer capability, `use_knowledge: true`,
  and tenant `allow_model_processing: true`. It sends only sources
  explicitly labeled `model_allowed: true` and whose ACL allows the
  caller. Public/internal are eligible for opt-in; confidential/restricted
  resources cannot be model-enabled. Text-to-SQL likewise requires tenant
  and table model opt-in before passing schema to the planner. Direct SQL
  remains offline against authorized sources; source connector credentials
  never enter the model prompt. Governance doesn't prevent an authorized
  caller from receiving confidential/restricted data via local queries.
- A basic sensitive-data screen blocks common secret assignments, selected
  token prefixes, private-key markers and formatted CPF patterns in model
  questions/context/catalog before model execution. This is a conservative
  heuristic, not robust PII detection, redaction or a compliance guarantee.
  Review model eligibility with data owners before enabling it. Questions
  may still themselves contain sensitive information; never send
  unapproved data to providers.
- Memory sessions, public web search, verbose generation logging and
  multimodal vision model ingestion are disabled in enforced mode. This
  avoids reusing stale memory after revocation or sending unclassified
  images to a model. Existing local-mode artifacts remain on disk and must
  be protected or removed by the operator before deployment.

### Interfaces and audit

| REST (authenticated) | MCP tool |
|---|---|
| POST /v1/knowledge/query | query_knowledge |
| GET /v1/governance/identity | get_governance_identity |
| GET /v1/governance/audit | get_governance_audit |

Existing protected REST/MCP operations are gated by their capability.
Unauthorized roles/credentials return 403/401 respectively; invalid
settings or missing audit storage return 503. Resource queries expose
only the authorized corpus; ungranted documents are absent from results.
Unknown/unauthorized table names share the existing invalid SQL/config
error path. The health endpoint is liveness only.

A dedicated SQLite database records timestamp, authenticated tenant and
principal (if known), fixed operation, decision and policy SHA-256.
Authorization allow/deny and sensitive model blocks are recorded without
prompts, document text, SQL, raw keys or tokens. An allow event is a policy
decision, not an execution-completion record. An auditor can inspect
aggregated counts only for its tenant. Unknown identities are unattributed.
The database is created with restrictive permissions when possible; use a
dedicated trusted path, monitor capacity (100,000 decisions / 64 MiB file
check), securely archive/rotate offline and restrict OS access. No automatic
log deletion or tamper-proof signature. Audit write failure denies new
operations rather than silently allowing access.

For Docker Compose, mount a reviewed `./governance` directory read-only
and set `STARTER_GOVERNANCE_POLICY=/app/governance/policy.yaml` and
`STARTER_GOVERNANCE_AUDIT=/app/state/governance-audit.sqlite3`; configure
secret injection for all principal keys. The persistent audit volume and
source mounts are operator-owned, not tenant-accessible. Enforce TLS and
authentication at a trusted reverse proxy before any network deployment.
Do not expose the development bind or raw file/DB volumes to clients.

### Security scope and verification

This starter is not a production multi-tenant platform. All sources still
live in an operator trust domain and snapshot parsing happens in one
trusted process. No individual provider ACL synchronization, dynamic
row/column policy, identity federation/OIDC/JWT, rate limiting, tenant
encryption keys, complete DLP, retention enforcement, physical data
separation, sandbox for arbitrary Python or tamper-evident audit trail.
Source owners must grant the correct resource identity and retain control
over model providers. The operator/OS administrator is trusted, and can
inspect or replace source and policy files. Run independent security
review and load testing before regulated deployments. Authorization tests
cover cross-tenant, per-principal, concurrent calls, role escalation,
revocation, model restrictions, local/enterprise/media ACLs, SQL planner
isolation and audit failure; no real model call is needed.

## v2.8 — Agentic RAG

Use `agentic` explicitly when a question contains several retrieval facets
or relationships. Existing search, summary, overview and graph strategies
remain unchanged. The native CrewAI Article Flow still owns generation.

```mermaid
flowchart TD
    Q[Question and fixed profile] --> P[Bounded facet planner]
    P --> R[Search or GraphRAG per facet]
    R --> C{Lexical evidence covers facet?}
    C -->|No| A[Try alternative backend once]
    C -->|Yes| M[Deduplicate and allocate evidence across facets]
    A --> M
    M --> V{Returned evidence covers all facets?}
    V -->|No| X[Report gaps; abstain from generation]
    V -->|Yes| G[Native CrewAI generation]
    G --> K[Validate original citations for all facets]
```

- Rules split bilingual conjunctions, question marks and semicolons into up
  to four unique facets, merging excess into the last step rather than
  dropping them. Relationship keywords select GraphRAG.
- Optional tool-free native CrewAI planner (`STARTER_AGENTIC_PLANNER=crewai`)
  receives only those question facets, selects search/graph and orders
  them; validated Pydantic output must preserve every query verbatim.
  Invalid output or provider failure falls back to rules. The default is
  rules, with no extra LLM call. The existing `auto` profile router may
  separately use its configured model in local mode.
- Each facet has one initial retrieval and at most one alternative backend
  attempt. All calls reuse existing retrieval and the same fixed profile,
  so there are at most eight retrieval calls, each returning up to five
  candidates, and at most five final unique hits (four for generation).
  No SQL, arbitrary tools, web search, recursive routing or unbounded loops.
- Evidence is allocated across facets before filling remaining gaps.
  Original document/chunk IDs, provenance, locators and media metadata
  remain intact. Coverage requires all non-stopword normalized lexical
  terms of a facet to occur in returned excerpts/sections (possibly across
  hits), not merely among discarded internal candidates. This is a
  conservative heuristic, **not** entailment, factual verification, semantic
  relevance, or proof that evidence answers the question. Synonyms,
  inflections, short queries, ambiguous conjunctions and implicit references
  can lead to false negatives or false positives.
- Inspect status `covered`, `partial` or `no_evidence`, planner method,
  number of retrieval calls, each facet's attempted backends, candidate
  count, original citations and missing terms. A partial report is valid
  for inspection, but generation stops with `missing_sources` before
  contacting the writing crew when coverage is incomplete. Even with
  coverage, generation must cite retrieved chunks covering every facet;
  ordinary Flow retries apply to incomplete citations. Session memory is
  disallowed for agentic generation. Claim-level grounding remains future work.
- Governed mode always forces rules (no external planner) and every
  retrieval uses the existing authorized corpus and BM25 policy; generation
  still enforces model-eligible ACLs and sensitive-content screening.
  No additional privileges, no remote graph store or cross-tenant cache.
  Local mode can use existing configured embeddings/reranking; enabling
  CrewAI planning sends question facets to Groq. Langfuse Flow spans record
  only method/counts/status/latency, disabled in enforced mode.

### Inspect agentic retrieval without a model key

```bash
STARTER_KNOWLEDGE_DIR=examples/agentic STARTER_RETRIEVAL_MODE=bm25 \
  python -m crewai_starter.inspect_knowledge \
  --topic "retention policy and recovery RPO" --strategy agentic --limit 2
```

This returns `route`, `hits` and `agentic_report`. To see abstention,
replace "recovery RPO" with "unobtainium". For generation (requires Groq):

```bash
STARTER_KNOWLEDGE_DIR=examples/agentic STARTER_RETRIEVAL_MODE=bm25 \
  python main.py --topic "retention policy and recovery RPO" \
  --use-knowledge --knowledge-strategy agentic --output agentic-article.json
```

REST: `POST /v1/knowledge/query` with the usual authenticated header:

```json
{"topic":"retention policy and recovery RPO","strategy":"agentic","limit":2}
```

MCP: call `query_knowledge` with the same arguments. The new optional
`agentic_report` field is null for existing strategies. For article
generation, use `POST /v1/articles` or MCP `generate_article` with
`use_knowledge: true` and `knowledge_strategy: "agentic"`.

```bash
python -m crewai_starter.agentic.evaluate
```

The small synthetic regression measures document recall at the same
two-hit budget for both standard search and agentic retrieval, full
lexical coverage, partial gaps and no-match abstention. It is not a
production workload or a guarantee of improvement. Repeated retrieval may
increase latency, indexing work and remote costs in local deployments;
call-count bounds are not a wall-clock deadline, a token budget or rate
limiting. The corpus should be stable during a request; no transaction
pins all subqueries to a single corpus version. No live model key is needed
for CI; the optional CrewAI planner and writer are tested with mocks.

## v2.9 — Evaluation & AI Reliability

The operator-only evaluation harness adds versioned golden datasets, ranking
metrics, recorded-answer checks, optional semantic judges and CI quality
gates. It runs separately from the REST/MCP service and does not change
the production retrieval or generation policy.

```mermaid
flowchart LR
    G[Versioned goldens and corpus] --> R[Fixed local retrieval]
    R --> M[Retrieval metrics]
    A[Recorded answers and citations] --> C[Answer regression checks]
    R --> C
    C --> J[Optional external semantic judge]
    M --> Q[Overall and per-domain gates]
    C --> Q
    J --> Q
    Q --> O[JSON report and exit status]
```

### Offline benchmark and quality gates

```bash
python -m crewai_starter.evaluation
python -m crewai_starter.evaluation --answers examples/evaluation/answers.json --report evaluation-report.json
```

The default corpus and 13 synthetic cases span legal, technical, structured
CSV, long-document, petition, LinkedIn, Instagram, Facebook, X, enterprise
GraphRAG, and mixed agentic retrieval (including partial and no-evidence
cases). All examples are artificial, not real legal or enterprise facts.
The structured case evaluates document/record retrieval, **not** SQL
execution; existing structured-data tests cover that service separately.

Use `--dataset`, `--corpus`, `--gates`, and `--answers` to select
operator-reviewed files. Dataset schema v1 assigns a unique case ID, domain,
question, retrieval strategy/profile, expected status, reference answer,
document IDs with graded relevance (1–3), required phrases and known
forbidden phrases. The hit budget is 1–5 and the dataset is bounded at
200 cases. The runner fixes BM25, fixed chunks, rules planner, no persistent
index, no remote snapshots, reranking or telemetry; this provides a
reproducible baseline, not a comparison of all production configurations.

Metrics are macro-averaged across positive cases, globally and by domain:

| Metric | Definition |
|---|---|
| Precision@K | Distinct relevant documents found / K; short result lists are penalized. |
| Recall@K | Distinct relevant documents found / labeled relevant documents. |
| MRR@K | Reciprocal rank of the first relevant document, zero when absent. |
| NDCG@K | DCG with graded gains 2^grade−1, normalized by the ideal ranking. |
| Status accuracy | Expected hits, covered, partial or no-evidence status. |
| No-evidence accuracy | Correct abstention on negative retrieval cases only. |
| Retrieval latency | Nearest-rank p50/p95, measured in this process (includes cold start). |

Duplicate chunks from the same document consume ranking slots but cannot
earn repeated relevance credit. Negative cases are separate from positive
ranking means (not treated as perfect recall). Default gates require 50%
precision and 100% recall, MRR, NDCG and status accuracy on this tiny
synthetic dataset. Apply thresholds per domain as well as overall. Status
and answer pass-rate gates can be configured; latency/cost thresholds are
optional and missing required metrics fail the gate.

### Recorded-answer evaluation

`answers.json` is a manually curated **synthetic replay fixture**; its
scores are not live LLM quality measurements. Replace it with outputs
captured from a candidate release, using one record per case ID:

```json
{
  "version": 1,
  "records": [
    {
      "case_id": "example-id",
      "answer": "The candidate answer text",
      "abstained": false,
      "citations": [
        {"document":"example.md","chunk_id":"0123456789abcdef0123456789abcdef"}
      ],
      "prompt_tokens": 120,
      "completion_tokens": 35,
      "latency_ms": 1000
    }
  ]
}
```

Replace the illustrative ID with the exact original document/chunk pair
from the model output. A known abstention uses `abstained: true` with an
empty answer and no citations. Capture real token counts/latency only if
available; missing measurements stay null. When supplying a `--rates`
JSON file with `input_usd_per_million` and
`output_usd_per_million`, estimated recorded costs are calculated from
supplied counts, not guessed. Costs exclude embedding/judge/tool calls
and are not billing records.

The offline checks evaluate required phrase coverage, presence of known
forbidden phrases, exact citation ID membership in the current retrieval,
and whether required phrase tokens appear in cited text. Valid IDs alone
are not enough. These are **lexical proxies**, not general hallucination
detection, entailment or proof of answer correctness. Synonyms, negation,
contradictions outside the annotated phrases, and unrelated co-occurrences
can cause errors. For partial/no-evidence cases the expected answer is
abstention. Use `require_answers: true` in a gates file when replay must
be mandatory. Without an answers file the CLI evaluates retrieval only.

The report includes dataset/corpus/answer fingerprints, case IDs and
metrics, per-domain aggregates, threshold failures and pass/fail status;
no raw questions, answers, excerpts, or provider errors are written to
the report. Output is exclusively created (not overwritten). Exit 0
means passed, 1 quality regression, 2 invalid configuration/execution.
GitHub Actions runs the synthetic retrieval/replay gate and uploads
`evaluation-report.json` as a workflow artifact, in addition to the
existing regression tests. It does not run paid judges or generation.

### Optional semantic evaluation

For trusted non-sensitive benchmark data in a separate local process,
the native tool-free CrewAI judge can score faithfulness, answer relevance
and context precision using a typed score contract:

```bash
python -m crewai_starter.evaluation --answers examples/evaluation/answers.json \
  --judge crewai --allow-external --report semantic-report.json
```

This sends question, reference, recorded answer and retrieved passages to
the configured Groq model. Evaluation is opt-in, not automatically used
for production responses. Set `min_judge_faithfulness`,
`min_judge_relevance`, and `min_judge_context_precision` in a custom gate
file to require semantic scores; absent scores cannot pass these gates.
The judge itself can be biased, manipulated or incorrect. Calibrate
against human labels and use a distinct judge model where appropriate.

Optional Python adapters are provided in
`crewai_starter.evaluation.judges`: `ragas_score` uses the Ragas
Collections API (Faithfulness, AnswerRelevancy, ContextPrecision);
`deepeval_score` uses DeepEval's standalone Faithfulness,
AnswerRelevancy and ContextualPrecision metrics. The caller supplies the
specific configured LLM/embedding clients or DeepEval judge model.
Install these optional frameworks in a separately tested evaluation
environment; they are intentionally not dependencies of the serving
container. Both adapters accept the dictionary from `sample(case,answer,hits)`
and require `allow_external=True`. Examples:

```python
from crewai_starter.evaluation.judges import ragas_score, deepeval_score
# data = {"user_input": ..., "response": ..., "reference": ...,
#         "retrieved_contexts": [...]}
# llm, embeddings, model: explicitly configured clients
# ragas_score(data, llm=llm, embeddings=embeddings, allow_external=True)
# deepeval_score(data, model=model, allow_external=True)
```

Ragas and DeepEval adapters are Python integration points, not CLI judge
backends and not part of the default quality gate. They were validated
against mocked contracts; real package/model compatibility and live
scoring require separate validation. Their metrics have different
definitions and cannot be treated as interchangeable.

Official references:
- [Ragas metrics](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/)
- [DeepEval metrics](https://deepeval.com/docs/metrics-introduction)

### Governance and scope

The evaluator refuses to run in enforced governance mode rather than
bypassing tenant ACLs. Never point it at a production/customer corpus or
run it inside a shared serving process. Configuration overrides are
process-wide during the local benchmark; use an isolated CLI process
and stable corpus. External judges require explicit approval and may
transmit entire sample text. Never use regulated or secret inputs.
The report contains metadata and scores only, but case IDs and dataset
names must also be non-sensitive. The corpus is not transactionally
pinned, and the small synthetic tests are not a production load test.
No automatic release promotion, model selection, or claim-level
semantic verification is performed.

## v3.0 — Enterprise Agentic AI Platform

The final major release consolidates the starter into an extensible,
single-host enterprise reference architecture. The existing synchronous
CrewAI Flow, retrieval engines, data services, governance and evaluation
remain available. The durable platform is strictly opt-in.

```mermaid
flowchart TD
    U[Authenticated API / MCP / Admin console] --> Q[SQLite durable queue]
    U --> A[RBAC and exact owner checks]
    Q --> W[Dedicated single worker]
    W --> R[Reauthorize principal and policy revision]
    R --> C[Native CrewAI research and writing Flow]
    C --> K[Authorized knowledge / GraphRAG / Agentic RAG]
    C --> S[Separate tool-free CrewAI supervisor]
    S --> H[Await human review]
    H -->|Approve| P[Approved result via REST or MCP]
    H -->|Reject| X[Discard draft]
    W --> B[Run admission and observed token limits]
    C --> M[Operator model gateway]
    S --> M
```

### Quick start

Use existing installation and configure an API key and Groq model. For
a local trust domain, create a private state directory and configure
the same environment for API and worker:

```bash
mkdir -p state
# In .env:
# STARTER_JOBS_DB=state/jobs.sqlite3
# STARTER_JOBS_DAILY_LIMIT=25
# STARTER_JOBS_TOKEN_LIMIT=0
uvicorn crewai_starter.api:app --host 127.0.0.1 --port 8000
```

In a second terminal from the same repository and virtual environment:

```bash
python -m crewai_starter.platform.worker
# or process at most one queued job and exit:
python -m crewai_starter.platform.worker --once
```

Open [the local workflow console](http://127.0.0.1:8000/admin).
The static shell contains no private data: enter the service or principal
API key to submit, inspect, preview, approve, reject or cancel owned jobs.
The key is kept only in page memory, and content is rendered as plain
text, not injected HTML. Clear the key after use. Do not expose the
development listener to the internet; use TLS and a trusted reverse proxy.

Docker Compose: set `STARTER_JOBS_DB=/app/state/jobs.sqlite3` in .env,
then run `docker compose --profile jobs up --build`. The API and
worker mount the same trusted state volume and knowledge snapshots. The
worker exposes no port. This profile is optional; the original API
continues to work without a queue.

### Workflow templates

| Template | Authorized retrieval strategy |
|---|---|
| knowledge_briefing | Agentic RAG across authorized profiles |
| legal_research | Legal profile, focused search |
| technical_runbook | Technical profile, focused search |
| enterprise_analysis | Enterprise profile, GraphRAG |
| document_summary | Long-document profile, extractive summary context |

All templates reuse the existing typed native CrewAI Flow, require local
knowledge citations, allow at most two Flow attempts, and disable web
tools and session memory. Template arguments cannot select a path, tool,
tenant, model or credential. A second native CrewAI supervisor crew,
without tools, reviews the draft against the topic and recommends
approval or revision; it does not see independent evidence and is not a
factual verifier. A review recommendation is advisory. The human must
check citations and content before deciding.

### REST and MCP

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /v1/jobs | Submit template and topic; returns 202 |
| GET | /v1/jobs | List latest 100 owned jobs |
| POST | /v1/jobs/status | Status by job ID |
| POST | /v1/jobs/preview | Draft and recommendation for review |
| POST | /v1/jobs/decision | Approve or reject a draft |
| POST | /v1/jobs/cancel | Cancel a queued job |
| POST | /v1/jobs/result | Read approved result only |

All data routes require the existing X-API-Key authorization. Submit
example: `{"template":"technical_runbook","topic":"Diagnose Z731"}`.
Other operations accept `{"job_id":"<returned ID>"}`; decision also
accepts `"decision":"approve"` or `"reject"`. MCP exposes
`submit_job`, `get_job_status`, `list_jobs`, and `get_job_result`.
No MCP approval tool is provided; review and approval are explicit REST/UI
operations. The API cannot establish whether a human or an automated
client invoked the decision; enforce human procedures outside the API.

### Durable execution and review

Status transitions: queued → running → review → approved/rejected;
queued → cancelled; running → failed. SQLite transactions claim each
job and append status events atomically. One dedicated worker holds a
file lock while processing; the queue is FIFO, bounded at 1,000 stored
jobs. Restarting the worker marks interrupted running jobs failed,
rather than automatically repeating uncertain paid calls. A worker
cannot cancel a running provider request. The worker can poll, and
clients can poll job status, without holding an HTTP generation request.
A draft can be previewed by its owner during review, but does not appear
in the approved-result endpoint until a decision is recorded.
Rejection discards the logical draft value; it is not a forensic
secure-delete guarantee. The product is not an exactly-once distributed
queue; use a managed broker/orchestrator for multi-host deployment.

### Model gateway and cost controls

The common CrewAI LLM constructor now routes all existing crews,
planners, evaluation judge and supervisor through the operator's
`STARTER_LLM_PROVIDER=groq` (default/backward-compatible), or
`openai` in local mode only. For OpenAI configure `OPENAI_API_KEY`
and an explicit `OPENAI_MODEL` supported by the deployed CrewAI version.
The gateway does not automatically fail over to another provider, and
enforced mode remains restricted to Groq. A job records its model route;
a worker with a changed route refuses execution. No provider keys are
stored in the queue.

See [CrewAI LLM configuration](https://docs.crewai.com/en/concepts/llms).
OpenAI integration is a configuration path tested with mocks, not a live
provider compatibility guarantee.

`STARTER_JOBS_DAILY_LIMIT` sets global maximum job starts per UTC day
(default 25). This includes failed/interrupted jobs; the queue pauses
when the limit is reached. `STARTER_JOBS_TOKEN_LIMIT` optionally stops
a job before supervisor review if observed aggregate usage already exceeds
the threshold, and quarantines a draft if final observed total is above
it or usage is missing. Zero disables this threshold. Token usage is
collected independently of telemetry; incomplete observations are null.
Optional existing price variables estimate cost using reported prompt
and completion counts. Failed provider calls, hidden usage, tools and
embeddings may be unreported. These controls are not a hard token or
monetary preauthorization limit, provider billing cap or wall-clock
deadline. Direct synchronous article requests are outside these job
admission controls.

### Governed job security

Queue access uses the existing generate capability. Every submitted
record binds to tenant, principal and exact policy hash from authenticated
context (never caller fields). The worker looks up the operator-owned
principal configuration and reauthenticates with the currently configured
secret immediately before executing. Policy revision changes block old
job execution, preview and release even when unrelated to the job.
Rechecks occur before supervisor review and final completion; existing
in-flight provider calls cannot be withdrawn. The database permanently
binds to local or enforced trust mode; switching mode on the same
database fails closed. Local mode is a shared trust domain, not individual
identity isolation. Governance audit still covers authenticated access;
job transition events store status/timestamp, not a tamper-proof record
or distinct human reviewer identity. The owner can review their own job.
This intentionally does not grant operators access across tenants.

The database contains raw topics, drafts and citation metadata in
plaintext. Protect its parent directory, backups and volume; it is not
a tenant-encrypted storage service. Use an operator-controlled stable
path on a local filesystem, never a tenant-supplied path. Do not share
the queue file or worker secrets with tenants. The queue is intentionally
bounded and has no automated retention deletion; archive/rotate offline
when both API and worker are stopped, respecting retention requirements.
Keep in mind that changing database files resets the daily admission
counter. Do not use rotation to circumvent budget limits.

### Release validation

The platform adds offline tests for queue state, transactional claiming,
worker recovery, approval gates, token/daily budgets, owner isolation,
policy changes, REST/MCP and gateway configuration. Existing v2.9
quality gates remain in CI. No actual paid model calls are run in tests.
This is a modular single-host reference platform, not a production SLA,
distributed orchestration, SSO, immutable audit, independent dual-control
approval, or regulatory compliance certification.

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
- v2.2: optional rules/native CrewAI routing, semantic sub-chunking, parent-child retrieval, local or TEI reranking.
- v2.3: curated structured snapshots, tool-free Text-to-SQL, validated SELECT execution, CSV/Excel/Parquet/DuckDB/SQLite, optional PostgreSQL/SQL Server connectors and dbt metadata.
- v2.4: approved enterprise connectors, normalized code/API knowledge, atomic freshness-checked snapshots, source provenance, REST/MCP status.
- v2.5: typed entities and explicit evidence-backed relationships, bounded GraphRAG traversal, graph inspection REST/MCP/CLI, synthetic multi-hop benchmark.
- v2.6: native/scanned PDF, OCR images, native tables, opt-in local vision descriptions, media provenance, atomic snapshots and REST/MCP status.
- v2.7: opt-in tenant/principal RBAC, exact document/table ACLs, model eligibility and screening, local-only governed retrieval, mandatory authorization audit.
- v2.8: bounded agentic retrieval, optional tool-free CrewAI planner, backend fallback, per-facet evidence coverage, citation gate and gap inspection via REST/MCP/CLI.
- v2.9: versioned domain goldens, graded retrieval metrics, recorded-answer and citation checks, optional native CrewAI judge and framework adapters, local-only quality gates and CI artifact.
- v3.1: native deterministic business automations, strict batch contracts, CLI/REST/MCP and explicit exception handoff to the existing reviewed job queue.
- v3.0: opt-in durable workflow queue, five templates, separate CrewAI supervisor, explicit review and release, common model gateway, job admission/usage controls, authenticated REST/MCP and administrative console.
- v3.2: opt-in durable schedule and event queue, authenticated JSON/CSV ingestion, replay protection and independent deterministic trigger worker.
- v3.3: durable forward-only business process graphs, conditional decisions, explicit human approval, atomic handoff to existing agent jobs, owner-scoped history and process worker.
- v3.4: SaaS-mode trust binding, operator-managed per-tenant plans, quotas across durable jobs/processes/triggers and deterministic records, aggregate usage reporting and model-worker gate.
- v3.5: Jarvis deterministic mission coordinator, seven specialist CrewAI templates, mission-level approval and transactional delegation, status console, REST/MCP and SaaS mission entitlements.
- Future: distributed workers, independent approvals, OIDC, row/column policies, identity/ACL replication, graph databases and community summaries, incremental sync, ACL-aware retrieval, governed large-scale analytic execution, OCR/layout extraction, distributed jobs and authorization, larger benchmark datasets and production load testing.

## Português

Template Python modular para sistemas multiagentes com CrewAI. Configure agentes e tarefas por YAML, use Groq como provedor de LLM e exporte artigos em Markdown ou JSON validado por Pydantic. CrewAI Flows coordena o fluxo, mantém estado em memória e controla tentativas limitadas. A v3.0 consolida a plataforma com fila persistente, worker dedicado, templates de workflow, supervisão CrewAI, aprovação explícita, gateway de modelos e console de administração. Preserva as avaliações e quality gates da v2.9. Preserva Agentic RAG, busca e GraphRAG da v2.8. Preserva identidade, RBAC, ACLs, auditoria e isolamento lógico introduzidos na v2.7. Mantém CrewAI, FastAPI e MCP. Os testes automatizados não exigem credenciais reais.

## V4.0 — Production Foundation

The CrewAI-native digital workforce and SaaS entitlements from V3.5 remain
intact. V4.0 adds private Ollama inference (operator-configured, no paid API
key required), model/endpoint pinning for queued jobs, generic readiness
(GET /ready), supervised worker heartbeats and an offline backup/verification
CLI. Production mode requires enforced SaaS governance; local mode remains
available for development.

See [Production Foundation](docs/production.md) for VPS/Compose setup, model
validation, worker monitoring, TLS proxy example and disaster recovery.
This is a single-host production candidate, not distributed HA or a tested SLA.

## V4.1 — Enterprise Integrations

Opt-in native CrewAI Flow integration proposals for Gmail and Outlook drafts,
approved Teams channel messages, HubSpot tasks and Odoo sales order counts.
Exact per-tenant destinations, separate reviewer identity, explicit preview
digest, durable execution and conservative unknown-outcome recovery. REST and
proposal-only MCP, no automatic outbound retries. See [Enterprise integrations](docs/integrations.md).

## V4.2 — LLMOps & Model Economics

Optional operator-owned pricing/artifact profiles bind queued work to the
selected model configuration. Governed SaaS workers apply observed job and
daily cost brakes and quarantine incomplete/over-budget results. Offline
recorded model comparisons extend the existing citation and quality gates;
curated, explicitly approved training data can be exported as group-split
chat JSONL with checksums. See [LLMOps](docs/llmops.md) for details and limits.
No live training or automatic model promotion is performed.

## V4.3 — Data-Flow SaaS Client Portal

An opt-in, same-origin responsive Portuguese portal at `/portal` turns the
existing CrewAI APIs into a client workspace: Jarvis missions, agent job
review and release, deterministic automation, guided processes and schedules,
integration proposals and independent reviews, tenant usage, and audit.
The server remains the sole authorization and quota boundary. No browser
storage, third-party scripts, CDN, public registration, billing or payment
processing. Enable only with enforced governance and SaaS mode; serve via HTTPS.
See [portal setup and limitations](docs/portal.md).

## V4.4 — Identity Management, Corporate SSO & Controlled Onboarding

Optional corporate login using OpenID Connect Authorization Code + S256 PKCE,
operator-pinned RS256 signing keys, exact issuer/audience/subject verification,
and server-revocable Secure/HttpOnly sessions. Existing CrewAI agents, governed
roles, worker credentials and tenant quotas remain the authorization boundary.
The portal adds a tenant-scoped member directory and SSO session revocation,
while operator CLI supports controlled identity onboarding. No self-service
registration or billing. Default off; configure and validate with HTTPS and a
real identity provider before production. See [identity setup](docs/identity.md).

## V4.5 — Billing, Subscriptions & Monetization

Optional operator-controlled monthly BRL billing ledger for the existing SaaS
platform. Immutable per-tenant tariff snapshots, included units and overages,
transactional metering of started agent jobs, automation records and accepted
processes; prior cycles remain stable after pricing changes. Tenant portal
shows commercial usage statements only. Operator CLI opens and closes cycles
and reports model-cost contribution with explicit missing-cost indicators.
No payments, taxes, NFS-e, real invoice issuance or automatic collection.
See [billing setup](docs/billing.md).

## V4.6 — Visual Workflow Builder

Optional first-party Portuguese low-code editor in the SaaS portal with
a selectable graph canvas, typed node palette and inspectors, conditional
routes, human approvals, CrewAI agent steps, saved immutable versions and
execution history. Designs compile into the existing forward-only
ProcessRequest contract; no arbitrary scripts, unrestricted nodes, or
secondary execution runtime. Validation and save do not run agents or meter
work; explicit saved-version execution uses the existing process worker,
quotas and V4.5 billing. Owner and policy revision isolation is enforced
server-side. Default off. See [workflow builder setup](docs/workflow-builder.md).

## V4.7 — Agent Marketplace

Optional curated marketplace for reusable CrewAI agent and automation
blueprints. Operator publishes immutable, versioned packages and sets
tenant/plan audience grants; customers configure their own typed inputs
and install a private workflow version. Catalog blueprints carry topology,
allowlisted rule/template types and metadata only, never tenant records,
agent topics, credentials, arbitrary scripts or connector destinations.
Installation is idempotent, transactional and does not run or charge work;
execution uses the existing V4.6 workflow builder and V4.5 billing.
Eleven example packages cover legal, technical, finance, commercial,
administration, architecture, projects, marketing, quality and knowledge
use cases. No public third-party publication or payment processing.
See [marketplace setup](docs/marketplace.md).

## V4.8 — SLA & Operational Observability

Optional tenant-scoped service objectives, observed HTTP success and latency,
agent/queue metrics, retained process/trigger outcomes and reserved automation
volume. The operator can collect local readiness samples with explicit coverage
and inspect tenant reports through a trusted CLI; tenant administrators use the
portal or authenticated report API. See [operational guide](docs/operations.md)
for definitions, configuration, scheduling and external uptime limitations.

## V4.9 — Intelligent Notifications & Incident Management

Optional, deterministic SLO incident lifecycle with consecutive evaluations,
tenant-scoped acknowledgement and recovery, operator-only readiness incidents,
fixed runbooks and durable notification outbox for SMTP email, Slack incoming
webhooks and configured Teams Workflows. No automatic job replay or new model
calls. See [incident management guide](docs/incidents.md) for configuration,
scheduler, delivery semantics and restore quarantine.


## V5.7 — Automation Sandbox

Synthetic scenario testing for saved native workflows, shared deterministic rules, expected outputs, branch coverage, hypothetical agent costs and independent publication/revocation. Opt-in; no model or external execution in simulation. See [Automation Sandbox manual](docs/automation-sandbox.md) and [roadmap](docs/roadmap-v6.md).


## V5.8 — Multi-Agent Supervisor

Three independent, metered, tool-free CrewAI specialists review aggregate synthetic workflow evidence. Explicit bounded retries, structured advisory results and independent human review; no automatic publication or permission changes. See [Supervisor manual](docs/multi-agent-supervisor.md).


## V5.9 — Process Intelligence

Retained workflow-version event mining, path and wait statistics, cost coverage, tenant aggregate and review-only improvement proposals. No model calls or automatic production changes. See [Process Intelligence manual](docs/process-intelligence.md).
