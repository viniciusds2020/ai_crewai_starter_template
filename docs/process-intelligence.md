# V5.9 — Process Intelligence

Read-only process mining of retained native saved-workflow run links and
process event histories. No LLM call, connector invocation or production
admission. Existing CrewAI workers are unchanged.

## Configuration
Back up state offline, rebuild containers, run `python -m crewai_starter.ops init`,
then preflight/readiness. Enable enforced SaaS, the workflow builder and:
```dotenv
STARTER_WORKFLOW_BUILDER=on
STARTER_PROCESS_INTELLIGENCE=on
```
The feature is off by default. The owner with automation capability can inspect
each exact saved workflow version; the saas_usage capability exposes only a
tenant aggregate for the current policy revision, without workflow, process,
step or principal IDs. Independent same-tenant sandbox_review principals can
acknowledge proposals or request changes. No role escalation.

## Indicators
- Cohort: saved workflow runs created during 7, 30 or 90 UTC calendar days,
  including today. Status as of report time. Policy revision and retention limit
  visibility; missing or mismatched links and invalid traces are reported.
- Completion/failure rate: denominator is matched terminal runs (including
  rejected/cancelled). Interventions: fraction of valid traced runs with an
  explicit human approval wait. Agent waits include inference and review.
- End-to-end p50/p95: created to updated for terminal runs with valid times.
  Nearest-rank percentiles, milliseconds, sample counts; null when no data.
- Human/agent wait: paired request/queue to decision/terminal event; unfinished
  waits counted separately, not imputed into completed wait durations.
- Paths: top 20 terminal step-ID sequences. Branch transitions and top 30 event
  intervals; intervals include queueing/scheduling and are NOT CPU/model duration.
  History contains up to 25 recent process summaries, no record values or topics.
- Known model cost: unique linked agent jobs, configured-rate or LLMOps
  estimated micro-USD; known/unknown counts and observed complete token reports.
  Unknown costs are not imputed as zero; partial totals and source coverage are
  explicit. No invoices, infrastructure cost, integration costs, or ROI claim.
- Heuristic recommendations with numeric evidence: collect history (<3 terminal),
  inspect failures/exceptions, review waits (at least 3 completed samples and
  P95 human >=1h or agent >=5min), investigate cost or trace gaps. These thresholds
  are product defaults, not SLA or statistical causal inference.

## Improving a process
Open **Inteligência de processos**, select workflow/version and period.
Inspect the metrics and choose an evidence-supported recommendation.
Explicitly register a proposal using the report evidence digest. If data changed,
refresh and review the new evidence. The proposal stores a bounded immutable
snapshot and is idempotent by event. A different same-tenant reviewer can
acknowledge it or request changes; no workflow is edited, no permission is
granted, and no job is queued. If a design change is needed, manually save a new
version, test it in V5.7 and request independent publication. Enable the V5.7
sandbox gate if it must be enforced for saved workflow execution. This feature
does not independently change or enforce publication policy.
 
## API
- POST /v1/process-intelligence/report {workflow_id,version,days}
- POST /v1/process-intelligence/tenant {days}
- POST /v1/process-intelligence/propose {workflow_id,version,days,event_id,recommendation,evidence_digest}
- GET /v1/process-intelligence/proposals; POST /v1/process-intelligence/detail {proposal_id}
- GET /v1/process-intelligence/review/pending; POST /v1/process-intelligence/review/detail {proposal_id}
- POST /v1/process-intelligence/review/decision {proposal_id,digest,decision:acknowledge|request_changes}

Bounds: existing 5000 run-link capacity, 30 event records per trace, 500
proposals globally and 50 per owner/current policy revision. Duplicate evidence
for the same version and recommendation cannot be proposed twice. No source
data is rewritten; disabling the feature retains evidence. Reports derive
directly from SQLite within a bounded consistent transaction; no enterprise
data warehouse, long-term event retention, causal process conformance or
live load/security validation is claimed. Retained incomplete traces can bias
results; review sample counts and coverage before making business decisions.
