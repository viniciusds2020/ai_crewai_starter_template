# V4.8 — SLA & Operational Observability

This optional layer adds operational evidence to native CrewAI jobs, flows and
processes without a new LLM call, external telemetry service or billing change.
The Data-Flow operator owns the SLO targets; tenant administrators see aggregate
metrics for their own tenant only, across principals and policy revisions.

## Enable

Use enforced governance and SaaS mode. Copy
`examples/operations/profile.json` to the deployment's read-only governance
directory, customize the targets for every active plan, and configure:

```dotenv
STARTER_OPERATIONAL_OBSERVABILITY=on
STARTER_OPERATIONAL_PROFILE=/app/governance/operational-profile.json
```

Run `python -m crewai_starter.ops init` before starting/restarting the services
(or `docker compose run --rm api python -m crewai_starter.ops init`).
Run preflight. The existing jobs database contains the two new aggregate tables
and the operational history is included in its existing offline backup/restore.
Do not reuse tenant IDs for unrelated customers; existing tenant history follows
the ID. The feature is off by default.

## Tenant dashboard

Open /portal → Indicadores operacionais with a tenant-admin API key or an
authorized browser session. The equivalent API is
`POST /v1/operations/report` with `{"days":7}` (1, 7 or 30).
The server derives the tenant from the authorized identity; no tenant parameter
is accepted. Writers cannot access tenant-wide reports. A disabled feature
returns 404 once authenticated and authorized.

| Measure | Definition |
|---|---|
| HTTP success | Observed 2xx/3xx / observed (2xx/3xx + 5xx); 4xx counted separately |
| HTTP p95 | Upper bound of fixed latency histogram for successful replies; overflow reported separately |
| Agent success | Review/approved/rejected / (review/approved/rejected + failed); human rejection is not a model execution failure |
| Agent queue/execution p95 | Exact nearest-rank p95 for known durations, execution ends at first review/failure event |
| Processes | Current states of retained processes and terminal end-to-end duration (includes waits and human decisions) |
| Triggers | Current states of retained trigger runs |
| Automation | Reserved attempts and records, not confirmed successes |

Windows are UTC calendar days including the partial current day. Job, process
and trigger metrics are creation cohorts of retained records as of report time,
not historical snapshots. Offline rotation/purge changes cohort coverage.
Unknown durations are excluded and sample counts shown. HTTP status is not a
measure of answer correctness. Metrics exclude unauthenticated/denied requests,
the report endpoint and public endpoints. Latency uses the monotonic clock
through response creation, excluding telemetry writes and network transfer.

SLO values use basis points (9950 = 99.50%) or milliseconds. Insufficient samples
return no_data; histogram overflow fails a sufficiently sampled latency target.
Targets apply the current profile, not historical contractual terms. The
deterministic plan may have no agent samples by design.

## Operator (Data-Flow)

Only trusted host/CLI access can query another tenant or deployment-wide
readiness. Schedule the following **every 5 minutes** using host cron/systemd
or your orchestrator (not installed automatically):

```sh
docker compose exec -T api python -m crewai_starter.ops operational-sample
docker compose exec -T api python -m crewai_starter.ops operational-status --days 7
docker compose exec -T api python -m crewai_starter.ops operational-report --tenant demo_a --days 30
```

The sample invokes native readiness/preflight (configuration, storage,
required worker heartbeats); it is not a synthetic public HTTP check. Each UTC
five-minute slot stores its first observation only. Missing slots are unknown,
never counted as available; the operator report reports coverage and observed
readiness separately, and withholds the readiness objective when coverage is
below the configured minimum. A sample command exits 2 when current readiness
is not OK. No client sees deployment-level or other tenant metrics.

For real external uptime, DNS/TLS/proxy availability and outage alerts, add an
independent external monitor (e.g. alert on /ready from outside your VPS), as the
local sampler cannot write while the server or storage is down. This version does
not implement notifications, contractual SLA credits or an HA architecture.

## Operational boundaries

API telemetry is best effort: storage failures emit a fixed warning and cannot
replace the business response. Writes occur after the endpoint transaction on a
worker thread, with the existing SQLite timeout; there is added response overhead.
Use load tests before choosing a production SLO. Reports cannot quantify samples
lost during telemetry failure or downtime. Daily aggregates and readiness slots
are pruned on subsequent observations after 35 days; the API table has a hard
4096-row bound. No request payload, query string, credential, URL, principal,
document or error detail is stored by the observation layer. Existing SQLite
single-host and backup limitations remain. Disable the feature to stop
collection; historical data remains until normal retention or offline removal.
