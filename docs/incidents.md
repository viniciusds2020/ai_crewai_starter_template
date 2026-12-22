# V4.9 — Intelligent Notifications & Incident Management

Opt-in deterministic operational incident detection over V4.8 SLOs.
No LLM calls, model retries, billing actions or external integrations are
triggered by incident recognition. Tenant administrators can acknowledge
their own incidents; auditors can read, but cannot acknowledge. Deployment
readiness incidents are visible only to the operator.

## Configuration

Enable V4.8 first (see [operational guide](operations.md)). Copy
`examples/incidents/profile.json` into your read-only governance directory:

```dotenv
STARTER_INCIDENTS=on
STARTER_INCIDENT_PROFILE=/app/governance/incident-profile.json
```

Run `python -m crewai_starter.ops init` before restarting services, then preflight.
The default profile has no outbound routes, so detection can run without
external credentials. The profile sets failure/recovery evaluation slots (1–12)
and 1, 7 or 30 calendar days for tenant aggregates. Defaults: two consecutive
five-minute slots with failing/passing values, one-day window.

### Notification routes

Only an operator can configure routes, and each scope is either one exact active
tenant ID or `@deployment`. The following are independent examples to insert
into the profile's routes array; configure secret values outside source control:

```json
[
  {"alias":"ops_slack","scope":"@deployment","channel":"slack","secret_env":"STARTER_ALERT_OPS_SLACK"},
  {"alias":"demo_a_teams","scope":"demo_a","channel":"teams","secret_env":"STARTER_ALERT_DEMO_A_TEAMS"},
  {"alias":"demo_a_email","scope":"demo_a","channel":"email","secret_env":"STARTER_ALERT_DEMO_A_SMTP_PASSWORD",
   "recipient":"ops@example.com","sender":"alerts@example.com","smtp_host":"smtp.example.com",
   "smtp_port":587,"smtp_user":"alerts@example.com"}
]
```

Slack accepts an operator-provisioned HTTPS incoming webhook at hooks.slack.com.
Teams requires an operator-provisioned Workflow HTTP trigger accepting
`{"text":"..."}` and configured to post to the intended channel; supported
endpoint suffixes are .logic.azure.com and .environment.api.powerplatform.com.
This is not a generic Teams connector; configure and test your own workflow.
SMTP supports authenticated STARTTLS (587) or implicit TLS (465) with certificate
verification. Do not use actual customer data during setup. All messages contain
only scope, incident ID, signal, severity, lifecycle event and a fixed runbook.
The operator must verify destinations, privacy and authorization before enabling
them; a scope may have multiple destinations. Route aliases and secret env
references must be unique. URL fingerprints bind queued webhook events to the
original destination; changes block pending events. SMTP passwords may rotate
without changing the binding. No secrets or provider response bodies are exposed.

## Lifecycle and scheduling

On a trusted host, schedule the following every five minutes, serialized
with your existing VPS scheduler:

```sh
# Run scan even when sample exits 2 (not ready).
docker compose exec -T api python -m crewai_starter.ops operational-sample
docker compose exec -T api python -m crewai_starter.ops incident-scan
docker compose exec -T api python -m crewai_starter.ops incident-deliver
```

No scheduler is installed automatically. If an evaluation crosses a five-minute slot boundary, it fails without transitions; use a sufficiently fast scheduler and monitor exit codes. The scanner evaluates each active
tenant's four V4.8 SLOs and the deployment's current-slot readiness sample.
Missing, insufficient or unavailable tenant-report data resets the streak and does not open or close an
incident. Report failures increment a fixed aggregate report_errors count and return exit 2, without suppressing deployment readiness evaluation. Consecutive evaluations of the same aggregate are not independent
failure events. A skipped five-minute slot resets the streak. A second scan
in the same slot is ignored for each signal; a backwards clock cannot repeat
old transitions. One open or acknowledged incident per scope and signal;
after sufficient passing evaluations it resolves, and a later breach can open
a new incident. Detection is only as complete as local telemetry; independent
external uptime monitoring remains necessary.

Open /portal → Incidentes, or use:

- GET /v1/incidents (saas_usage; at most 100 recent, open first)
- POST /v1/incidents/acknowledge with `{"incident_id":"..."}`
  (incident_manage, granted to tenant_admin only).
- Acknowledgement is idempotent and never resolves an incident. Movement to
  resolved is driven by recovery evidence only.

Operator commands:

```sh
python -m crewai_starter.ops incident-list --scope @deployment
python -m crewai_starter.ops incident-list --scope demo_a
python -m crewai_starter.ops incident-acknowledge --scope demo_a --incident-id INCIDENT_ID
python -m crewai_starter.ops incident-outbox
```

Fixed runbooks recommend investigation and human-approved corrective action.
The system deliberately does not restart services, change models or replay
failed jobs, because those can duplicate external effects and token charges.

## Notification outbox and restore

The incident transition and corresponding per-route outbox items commit together.
Delivery is at-most-one automatic attempt per item, not exactly-once delivery:
a claim commits before network I/O, successful transport acceptance is marked
delivered, and any exception is marked uncertain. A crash leaves sending rows,
which the next exclusive delivery run marks uncertain without retry. A changed
route is blocked. The operator should inspect uncertain/blocked counts and
reconcile separately; there is no automatic replay or provider delivery receipt.
The delivery command processes at most 20 items per invocation and returns
exit 2 on newly uncertain/blocked items. No HTTP redirects are followed.
Scheduled dispatch needs outbound access and a private operator-controlled
configuration. There is no live notification test in CI.

Existing offline backups include incident tables in jobs.sqlite3. Stop the
API, workers **and incident scheduler** before backing up or restoring.
**After restoring**, before restarting any delivery task, run:

```sh
python -m crewai_starter.ops incident-quarantine --offline-confirmed
```

This marks restored pending/sending notifications uncertain rather than guessing
whether they previously reached their destinations. Keep incident history for
audit and plan offline rotation: hard bounds are 4,000 incidents, 12,000
outbox rows and 1,024 monitor rows. At capacity new transitions fail closed;
no old evidence is silently erased. Unknown/inactive routes fail configuration
validation; remove their route before disabling a tenant. Do not recycle tenant
IDs. SQLite single-host, clock and existing backup limitations remain.
