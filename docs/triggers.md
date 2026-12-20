# v3.2 — Scheduling, Webhooks & Connectors

The existing CrewAI deterministic Flow is now callable asynchronously through
persistent schedules and event ingestion. No additional LLM credentials, model
inference, external writes or network recipients are involved. The v3.1 hybrid
endpoint remains separate (model budget and human-review controls are unchanged).

```mermaid
flowchart TD
  S[One-time / finite interval schedule] --> Q[SQLite run queue]
  W[Authenticated JSON webhook] --> Q
  C[Authenticated CSV adapter] --> Q
  Q --> R[Dedicated trigger worker]
  R --> A[Revalidate owner and policy]
  A --> F[Native CrewAI deterministic Flow]
  F --> H[Owner-scoped persisted decisions]
```

## Start locally

Use a private directory owned by the trusted service user, on a local disk.
Set this opt-in environment variable both for the API and trigger worker:

```sh
mkdir -p -m 700 state
export STARTER_TRIGGERS_DB="$PWD/state/triggers.sqlite3"
# Configure the existing service key (local mode) or governed principal keys.
uvicorn crewai_starter.api:app --host 127.0.0.1 --port 8000
# Separate shell with same configured environment:
python -m crewai_starter.triggers.worker
# Or process at most one due schedule and one queued run:
python -m crewai_starter.triggers.worker --once
```

Docker: set `STARTER_TRIGGERS_DB=/app/state/triggers.sqlite3` in the existing
private .env; run `docker compose --profile triggers up -d --build`. The API
and trigger worker share the state volume. For enforced mode, both need the
same policy mount, principal environment credentials and audit database.
Place the audit DB in the shared private state directory. Run only one
trigger-worker per local DB (exclusive file lock); don't share SQLite over NFS.

## REST API

All routes use the existing X-API-Key authorization boundary. In enforced mode
they require the automation capability (writer, analyst or operator); scope
is tenant + authenticated principal + policy revision. Local mode is a single
trust domain. API callers cannot supply owner identities or callback URLs.

| Method | Route | Result |
|---|---|---|
| POST | /v1/triggers/schedules | Create schedule (201) |
| GET | /v1/triggers/schedules | List owned schedules |
| POST | /v1/triggers/schedules/status | Inspect by schedule_id |
| POST | /v1/triggers/schedules/cancel | Stop future dispatches by schedule_id |
| POST | /v1/triggers/webhook | Queue JSON event (202) |
| POST | /v1/triggers/csv | Parse and queue CSV event (202) |
| GET | /v1/triggers/runs | Latest 100 owned runs |
| POST | /v1/triggers/runs/status | Inspect owned run by run_id |

### Webhook and CSV

```sh
curl --fail -X POST http://127.0.0.1:8000/v1/triggers/webhook \
  -H "X-API-Key: ${STARTER_API_KEY}" -H 'Content-Type: application/json' \
  --data-binary @examples/triggers/webhook.json
curl --fail -X POST http://127.0.0.1:8000/v1/triggers/csv \
  -H "X-API-Key: ${STARTER_API_KEY}" -H 'Content-Type: application/json' \
  --data-binary @examples/triggers/csv.json
```

The webhook accepts an event_id and the existing strict AutomationRequest.
Identical normalized payload and event ID (per owner, revision and source)
return the original run including status/result. Different payload with the
same scoped event ID returns 409. Retries after success do not enqueue again.
CSV is parsed from JSON text, capped at 64 KiB and 100 records, with exact
ordered headers, strict boolean true/false and nonnegative integer cents:

- document_intake: record_id,category,metadata_complete
- invoice_reconciliation: record_id,expected_cents,received_cents
- lead_triage: record_id,consent_to_contact,qualified

invoice_reconciliation optionally accepts tolerance_cents. IDs are opaque
identifiers, never personal identifiers. No formulas, external file path,
arbitrary URL, spreadsheet execution or data flow to an external service.
Integrations such as ERP, CRM, n8n or Power Automate may POST these contracts
with a dedicated suitably restricted credential over HTTPS. This is an
authenticated generic ingress, not a vendor-specific signed webhook verifier;
do not expose an unauthenticated route or substitute an API key for TLS.

### Schedule

Submit the following shape with first_run_at set to an actual ISO 8601
timestamp (timezone required) up to 365 days ahead. Example uses a generated
timestamp so it works when executed:

```sh
python - <<'PY' > /tmp/starter-schedule.json
import json
from datetime import datetime, timezone, timedelta
with open("examples/triggers/webhook.json") as f:
    automation = json.load(f)["automation"]
print(json.dumps({"automation": automation,
    "first_run_at": (datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat(),
    "interval_seconds": 300, "max_runs": 3}))
PY
curl --fail -X POST http://127.0.0.1:8000/v1/triggers/schedules \
  -H "X-API-Key: ${STARTER_API_KEY}" -H 'Content-Type: application/json' \
  --data-binary @/tmp/starter-schedule.json
```

Without interval_seconds the default is one run. Interval range 60 seconds
to 30 days; max_runs 1–100. The worker coalesces missed occurrences into one
dispatch, calculates the next time from dispatch time, and polls every two
seconds when idle. It does not implement cron, timezone-based calendar
recurrence or catch-up of each missed interval. Stored schedules repeat
the **same** supplied batch; they do not refresh external data. Scheduling
creation is not idempotent; inspect list before manually retrying uncertain
creation. Cancel stops future dispatches, not already queued executions.
Schedule completion means all runs were dispatched, not that they succeeded.

Runs persist queued/running/completed/failed status, source, schedule ID,
timestamp, result or sanitized error code. A completed run can have
review_required decisions; no external action is performed. Worker restart
marks previously running work failed/interrupted without replay. An owner
or policy revision change fails closed before executing, cancels subsequent
dispatches for that schedule, and prevents exposing the old result.
The worker rechecks policy after executing, retaining no result on revocation.

## Operational limits

- Opt-in single-host SQLite, 200 retained schedules, 5,000 retained runs.
  Capacity counts terminal records, by design; monitor and archive/rotate
  offline with workers and API stopped. Rotation removes old replay records.
- Private mode 0600 database; reserve disk space; back up and encrypt storage
  externally as required; stored batch and result data are not encrypted.
- Configure TLS, request-body size/rate limits and authentication at the
  ingress. Limit credential scope; no third-party vendor signing protocol.
- No automatic retries after worker execution failures; no SLA, HA, distributed
  lease, dynamic source polling, outbound ERP/CRM actions, hybrid scheduling,
  visual editor or MCP trigger mutation tools. Existing MCP run_automation
  remains synchronous. New triggers are exposed through REST and worker CLI.
- Keep payloads synthetic or non-sensitive and strictly limited to contracts.
  No LLM calls are required for these triggers.

## Local tests

```sh
python -m unittest discover -s tests -p test_v32.py -v
```

Tests cover real CrewAI, CSV validation, duplicate events and concurrent
submission, due/recurring schedules, missed interval coalescing, cancellation,
worker interruption recovery, API authentication, tenant isolation, policy
revocation, storage trust-mode binding and limits.
