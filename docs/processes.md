# V3.3 — Business Process Orchestration

The process coordinator persists an explicitly supplied, typed, forward-only
graph. It invokes the existing native CrewAI Flow for each deterministic
automation. Agent steps enqueue the existing CrewAI job (generation, supervisor,
budget checks and human review). No arbitrary Python, scripts, expressions,
external writes, connectors or tool names are accepted in a process definition.

```mermaid
flowchart TD
  A[Authenticated REST submission] --> DB[SQLite process and job store]
  DB --> W[Exclusive process worker]
  W --> D[Native CrewAI deterministic Flow]
  D --> C{Typed branch}
  C -->|Clear| E[End]
  C -->|Exception| H[Explicit human checkpoint]
  H -->|Reject| R[Rejected]
  H -->|Approve| J[Atomic agent admission]
  J --> Q[Existing job worker and supervisor]
  Q --> V[Existing human job approval]
  V -->|Approved| E
  V -->|Rejected| R
```

## Configuration and start

Use the existing `STARTER_JOBS_DB` setting; processes and agent jobs are stored
in the **same** SQLite database so job insertion and process transition are atomic.
The operator must create a private service-owned directory and protect the DB,
which holds unencrypted requests/results. The existing single-trust-domain local
mode or enforced RBAC mode applies. Use a different database for governance
audit; don't configure the audit database to be the job database.

```sh
mkdir -p -m 700 state
export STARTER_JOBS_DB="$PWD/state/jobs.sqlite3"
# Configure existing STARTER_API_KEY or enforced principal credentials/policy.
uvicorn crewai_starter.api:app --host 127.0.0.1 --port 8000
# Separate shell with same configured environment:
python -m crewai_starter.processes.worker
# Agent steps also need the existing model configuration and job worker:
python -m crewai_starter.platform.worker
# Single process transition for a manual smoke test:
python -m crewai_starter.processes.worker --once
```

Docker Compose: set `STARTER_JOBS_DB=/app/state/jobs.sqlite3` in .env; run
`docker compose --profile processes up -d --build`. For agent steps add
`--profile jobs`. Both workers and API share the state volume, policy and
principal credentials; existing agent worker also needs its model and knowledge
configuration. Run exactly one process worker and one existing job worker per
local DB; their file locks are distinct. Only trusted administrators should
access these processes and the local database.

## API

All routes retain the existing X-API-Key authorization, including enforced
owner and policy revision checks. Local mode is a single trust domain.

| Method | Route | Description |
|---|---|---|
| POST | /v1/processes | Submit typed graph (202), idempotent by event_id |
| GET | /v1/processes | List latest 100 owned process summaries |
| POST | /v1/processes/status | Inspect state and history by process_id |
| POST | /v1/processes/decision | Approve/reject current checkpoint by process_id and step_id |
| POST | /v1/processes/cancel | Cancel queued or approval-waiting process |

```sh
curl --fail -X POST http://127.0.0.1:8000/v1/processes \
  -H "X-API-Key: ${STARTER_API_KEY}" -H 'Content-Type: application/json' \
  --data-binary @examples/processes/invoice_review.json
```

Copy the returned process_id into the status/decision bodies. For example
status request is {"process_id":"<returned ID>"}. At waiting_approval, inspect
the actual current_step and previous decisions, then send process_id, step_id
and decision ("approve" or "reject"). Approve resumes from the configured next
step, reject stops the process. A stale or repeated decision returns 409 rather
than changing another checkpoint. A pending agent job must be reviewed via
the existing /v1/jobs/preview and /v1/jobs/decision endpoints. Its job_id is
exposed in process state/history. The process advances only after job approval.
The job result is retrieved using /v1/jobs/result, never copied into process
history or the next automation.

### Graph contract

- 2–12 unique steps, first must be an automation, at most two agent steps.
  Every edge must target a later existing step; all steps must be reachable.
  Every path terminates at an end. Payload is capped at 128 KB.
- automation: id, kind, automation (the existing typed AutomationRequest), next.
- branch: id, kind, source (earlier automation step), predicate (all_ready,
  has_review or has_blocked), if_true, if_false. Source must have executed on
  **every** incoming path. No arbitrary expression evaluation.
- approval: id, kind, next. Pauses until explicit human decision.
- agent: id, kind, job (existing allowlisted JobRequest), next. The request
  topic is explicitly authored by the caller. Prior raw records and agent
  outputs are never automatically added to prompts or downstream inputs.
- end: id and kind. Marks successful completion of the graph; this is not a
  guarantee that all business records passed validation or payments were made.

The supplied batches are fixed per automation step, not dynamically mapped
between steps. Conditions inspect only counts/results from prior automation.
A workflow author chooses when to require a process checkpoint; agent human
review is always enforced. Human decisions are advisory only, not payment,
posting, legal authorization or consent to contact.

Two examples are included: invoice_review is fully deterministic, while
agent_review optionally routes an exception through a person and an existing
knowledge-based agent. Model calls require the existing provider credentials,
knowledge corpus, daily budget and human review; no new provider is introduced.

## Persistence and security

- Event deduplication is scoped by tenant, principal, policy revision and
  event_id. Identical normalized process submission returns the existing
  process state; altered input for the same key returns 409.
- The process worker claims exactly one queued stage (or a terminal agent
  wait) per iteration. It polls idle every two seconds. Checkpoints and job
  waits survive restarts. Running stages at abnormal stop become failed
  interrupted, never replayed automatically. No partial agent enqueue:
  job insert, job event, process event and waiting state commit together.
- Completion, rejection and cancellation are terminal. A failed or cancelled
  agent fails its process, and rejection rejects its process. A pending agent
  job is not silently cancelled by a process API call. Cancel the queued job
  with the existing job endpoint if needed; running jobs cannot be cancelled
  by the current job worker.
- Automation capability is required for submission and process control.
  A graph containing agents also requires generate capability plus tenant
  model-processing permission at admission; the worker reauthorizes each
  step under the original owner and revision, including agent admission and
  completion. Existing job worker independently reauthorizes generation.
  No caller-supplied identity. After policy changes, previous revisions'
  history and approvals are inaccessible; ready work fails closed and waiting
  work stays paused or fails when it becomes eligible. An administrator may
  need to archive old records offline. Same-owner approval is not independent
  separation of duties.
- 500 retained processes globally; existing limits on job count remain.
  Monitor capacity and back up/rotate offline, keeping process and related
  job records together. Rotation removes deduplication guarantees. Keep
  payloads synthetic or non-sensitive, DB private, TLS and request/rate limits
  enabled at ingress. The database is not encrypted by this feature.
- This version exposes REST and a worker CLI. It does not provide BPMN import,
  visual designer, parallel branches, loops, variable mapping, cron-triggered
  process definitions, process MCP tools, outbound side effects, distributed
  workers, automated retry or HA. V3.2 schedules/webhooks remain independent
  deterministic automation triggers; a trusted caller can submit a process
  graph through REST. No additional agent paid calls are made by deterministic
  steps.

## Tests

```sh
python -m unittest discover -s tests -p test_v33.py -v
```

The suite exercises the real deterministic CrewAI Flow, graph validation,
branching, pause/resume, replay protection, atomic agent transaction rollback,
job approval/rejection boundaries, worker restart and locks, role and tenant
isolation and capacity. Agent admission and approval are exercised against
actual SQLite state with a synthetic draft; no paid model calls are made.
