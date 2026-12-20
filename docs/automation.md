# v3.1 — CrewAI Flows & Automation Engine

This additive release keeps CrewAI as the orchestration engine. Native
`@start`, `@router` and `@listen` methods route typed in-memory state into
completed or review-required results. Pure Python business rules evaluate
a bounded batch (1–100 records). Deterministic execution calls no model,
loads no model credentials, and performs no external writes.

```mermaid
flowchart TD
    A[CLI / REST / MCP] --> B[Validate and authorize batch]
    B --> C[Native CrewAI Flow]
    C --> D{All records ready?}
    D -->|Yes| E[Completed result]
    D -->|No| F[Review-required result]
    F --> G{Explicit hybrid request and review records?}
    G -->|No| H[Return decisions]
    G -->|Yes| I[Existing owner-scoped job queue]
    I --> J[Worker: CrewAI generation and supervisor]
    J --> K[Human review and approval]
```

## Templates and rule boundaries

| Workflow | Input | Rule | Outcome |
|---|---|---|---|
| `document_intake` | Opaque record ID, category, metadata_complete | Known category and complete metadata | ready; else review |
| `invoice_reconciliation` | Expected and received amounts in integer cents, optional tolerance | Absolute difference <= tolerance | ready if matched; else review |
| `lead_triage` | Opaque record ID, operator-provided consent and qualification flags | Missing consent blocks; otherwise evaluate qualification | blocked, ready or review |

Invoice amounts must be in the same currency; there is no currency conversion,
tax calculation, payment, accounting posting or settlement. Tolerance is a
caller-supplied rule, not an accounting recommendation. Document metadata is
provided by the caller, not extracted or legally validated. Lead consent is
an operator-provided indicator, not an independent legal verification or
authorization to contact anyone. No document contents, PII, contact address,
filesystem path, untrusted executable configuration or arbitrary tool can be
provided to these contracts. Use opaque IDs (not actual personal identifiers).
Results are advisory routing decisions, never an external action.

## Local CLI (zero inference)

```sh
python -m crewai_starter.automation --input examples/automation/document_intake.json
python -m crewai_starter.automation --input examples/automation/invoice_reconciliation.json
python -m crewai_starter.automation --input examples/automation/lead_triage.json
```

JSON results include decisions, counts, status and `llm_calls: 0`. IDs must
be unique within a batch. Inputs are bounded to 128 KiB in the CLI; invalid
input returns code 2 and a sanitized diagnostic. The flow itself is synchronous,
single-slot per process, stateless across calls and does not emit a durable
automation history.

## Authenticated REST

Start the existing API with the operator-configured service key and no real
model key for deterministic execution. In local mode:

```sh
uvicorn crewai_starter.api:app --host 127.0.0.1 --port 8000
curl -X POST http://127.0.0.1:8000/v1/automations/run \
  -H "X-API-Key: ${STARTER_API_KEY}" -H 'Content-Type: application/json' \
  --data-binary @examples/automation/invoice_reconciliation.json
```

The REST API serves typed OpenAPI schemas. Unknown workflows, extra fields,
duplicates, negative/non-integer amounts, and oversized batches are rejected.
The deterministic MCP stdio tool `run_automation` accepts the same JSON object.
Use the existing MCP setup; model credentials are not required for this tool.

## Optional hybrid path (asynchronous agent review)

The explicit `POST /v1/automations/hybrid` endpoint accepts the same automation
request nested under `automation`, plus a separate existing `JobRequest`:

```json
{
  "automation": {
    "batch": {
      "workflow": "document_intake",
      "records": [
        {"record_id": "opaque-001", "category": "unknown", "metadata_complete": true}
      ]
    }
  },
  "review_job": {
    "template": "technical_runbook",
    "topic": "Review the approved operating procedures for unclassified documents."
  }
}
```

The endpoint returns the automation result and a queued job status **only**
if at least one decision is `review`; completed and blocked-only batches
do not create a job. It never automatically copies records into prompts or
sends them to an agent. The caller explicitly supplies a non-sensitive topic
for separate knowledge-based advisory review, not automatic per-record
resolution. The job uses the existing owner-scoped queue, model gateway,
worker, budget and supervisor. Human approval is still required before
reading the approved result. The existing worker and configured job database,
model and knowledge corpus are required to process the job. Poll the existing
`/v1/jobs/status` endpoint, and use preview, decision and result endpoints
as before. The count `llm_calls: 0` only covers deterministic execution,
not later worker activity.

Hybrid requests create a new job on every eligible submission; do not replay
automatically on an uncertain network response. Check the owned job list
first. V3.2 adds [deterministic triggers](triggers.md) with durable history and event deduplication. Hybrid job idempotency and distributed execution remain separate milestones.

## Governance and deployment

- Local mode retains the existing API key boundary. Enforced mode grants the
  deterministic `automation` action to writer, analyst and operator roles;
  reader/auditor roles do not obtain it. No model-processing permission is
  needed for deterministic evaluation. CLI and MCP use existing principal
  authentication; authorization decisions are audited.
- Hybrid requires the existing `generate` capability and tenant
  model-processing permission, and inherits the existing job checks.
  No bypass via another role or an automation rule.
- Keep credentials server-side; never include them in a batch or topic.
  The local queue is not encrypted and must not contain sensitive data.
- No connector sends e-mails, calls ERP systems, posts invoices, or contacts
  leads in this release. V3.2 provides a scheduler and authenticated JSON/CSV input adapters; see [triggers](triggers.md). No visual editor or outbound production connectors are implemented.
- Do not expose unbounded request bodies publicly: configure reverse-proxy
  body and request-rate limits. The batch schema bounds record counts, but
  FastAPI still parses the HTTP body before validation.
- This is a single-host building block, not a distributed production SLA
  or a compliance certification.

## Tests

```sh
python -m unittest discover -s tests -p test_v31.py -v
python -m unittest discover -s tests -v
```

Tests use synthetic records, the actual CrewAI router and local SQLite,
and do not invoke paid inference. Existing worker approval tests remain
in the regression suite.
