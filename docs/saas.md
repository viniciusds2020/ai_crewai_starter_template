# V3.4 — Multi-Tenant SaaS Platform (foundation)

Opt-in entitlements, tenant scoped quotas and aggregate usage for the existing
CrewAI starter. A tenant is an operator-provisioned organization with a stable
ID, explicit principal keys, existing document/table ACLs and a strict plan.
No public registration, payment processing, user-facing billing portal,
tenant-selected LLM credentials or physical database isolation are introduced.

## Enable

Set `STARTER_SAAS_MODE=on` together with `STARTER_GOVERNANCE_MODE=enforced`.
This combination is required. All tenants must have valid plans. Copy the
synthetic example [policy](../examples/saas/policy.yaml) into the private
operator policy directory. Provision distinct 32–512 character principal keys
in the environment; never use shared keys or commit production policies/secrets.
Empty document and table grants in the example intentionally grant no data.
Set only approved exact ACLs for actual customer resources. Tenant admin is
a reporting-only role; combine with other roles only intentionally.

Use new, private, service-owned SQLite databases for this mode:
```sh
mkdir -p -m 700 state
export STARTER_SAAS_MODE=on
export STARTER_GOVERNANCE_MODE=enforced
export STARTER_GOVERNANCE_POLICY="$PWD/governance/policy.yaml"
export STARTER_GOVERNANCE_AUDIT="$PWD/state/saas-audit.sqlite3"
export STARTER_JOBS_DB="$PWD/state/saas-jobs.sqlite3"
export STARTER_TRIGGERS_DB="$PWD/state/saas-triggers.sqlite3"
# Also set principal credentials in a secure runtime environment.
uvicorn crewai_starter.api:app --host 127.0.0.1 --port 8000
```

For Docker Compose, use corresponding absolute paths under /app/state and the
existing governance mount; run API with the desired `jobs`, `processes` and
`triggers` profiles. All workers and the API need identical governance and
SaaS mode, policy, credentials and shared storage. Only the agent worker needs
model credentials for generation (agent job submission still validates the
operator's existing model route configuration). Current implementation is
single-host with logical tenant scope. Trust-mode bindings in both DBs prevent
reopening a SaaS database as legacy local/enforced storage or enabling SaaS on
a preexisting legacy DB. No implicit data migration is performed. Back up,
drain, and provision fresh SaaS state; do not bypass the mode marker.

## Plan and enforcement

| Field | Enforcement |
|---|---|
| code | Operator-defined plan label |
| active | Suspended tenants cannot authenticate, including usage endpoints |
| monthly_fee_brl_cents | Optional informational list price only; never a charge |
| jobs_per_day | Separate maximum job submissions and job starts per UTC day |
| max_active_jobs | Queued, running and review-waiting jobs |
| observed_tokens_per_job | Optional observed token threshold, 0 disables tenant threshold |
| max_active_processes | Queued, running and paused processes |
| max_active_schedules | Active schedules |
| max_pending_missions / max_retained_missions | Jarvis pending and retained mission limits (defaults 20 / 100) |
| max_retained_jobs / processes / schedules / trigger_runs | Per-tenant retained totals including terminal entries (defaults 250 / 100 / 50 / 1000) |
| trigger_runs_per_day | New webhook, CSV and scheduled run admissions per UTC day |
| automation_records_per_day | Records reserved across direct, hybrid, trigger and process execution per UTC day |

Quota exhaustion returns HTTP 429 for synchronous API admissions or a sanitized
tenant_quota failure for a worker automation/process. The same job admission
transaction covers agent jobs created by business processes. Counters include
all principals within a tenant and span policy revisions. Event replay that
identifies a previously queued identical trigger/process returns its original
state instead of consuming another admission. Direct automations and direct
job submissions are not idempotent. Attempted deterministic automation records
are reserved atomically before CrewAI execution and count even if subsequent
execution fails. The meter keeps only day, tenant, run and record counts.

Agent worker selects eligible jobs under tenant start quotas and the existing
global limit; saturated tenants do not block other queued eligible tenants.
The trigger scheduler skips a saturated tenant's due schedules until capacity
is available, and cancels stale or suspended schedules on dispatch. Per-tenant retained caps prevent repeated cancellation from trivially bypassing
active quotas; the operator must size caps across tenants. Global
retention caps, global daily job limit and one worker can still reduce service
availability. No weighted fairness or reserved SLA capacity is promised.

To prevent bypassing job budgets, SaaS mode blocks direct synchronous article
generation via REST/MCP/CLI and model-based Text-to-SQL; ordinary validated
SELECT remains governed. Existing generation, supervisor and model calls are
available through the job worker only. Knowledge/GraphRAG retrieval uses existing
enforced local rules. Tenant operators cannot access global snapshot metadata
or ingestion capabilities in SaaS mode. Ingestion remains a trusted deployment
operator maintenance operation outside the tenant-facing mode. Do not expose
shell, direct Python APIs or DB access to customers.

The observed per-job token threshold is the stricter of tenant and server
thresholds when both are nonzero. It checks reported usage after model work
and can stop the supervisor or quarantine output; it is **not a provider-side
hard token or dollar cap**. The next model call can overshoot a limit; use
provider quotas and external budget alerts as well. Existing model route and
provider settings are deployment-wide, not tenant-specific.

## Tenant reports

Both endpoints require the tenant_admin or auditor role and a valid active plan.
Owner/tenant identity derives from authentication, never a query parameter.

| Method | Route | Returned scope |
|---|---|---|
| GET | /v1/saas/plan | Own tenant entitlement configuration |
| GET | /v1/saas/usage | Own tenant aggregate usage for current UTC day/month |

```sh
curl --fail http://127.0.0.1:8000/v1/saas/usage \
  -H "X-API-Key: ${STARTER_PRINCIPAL_DEMO_A_ADMIN}"
```

Usage includes job admissions/starts, active jobs/processes/schedules,
trigger admissions, pending/retained Jarvis missions, retained resource totals, attempted automation runs/records, monthly observed
model tokens, jobs with complete/unknown token measurements, jobs with
cost estimates and the sum of **known** estimated costs in USD. Unknown
usage is not assumed to be zero. Cost estimates use operator-supplied
per-million-token rates captured by the existing worker and are not invoices,
provider billing, or exchange-rate conversions. Job counts include failed
attempts; neither query includes topics, document excerpts, record IDs,
other tenants, individual principal IDs or API keys. Jobs with interrupted
or missing usage appear as unknown. Two local DB snapshots are read
sequentially, not a globally atomic billing snapshot.

## Commercial and operational boundaries

- Plans are configured by a trusted deployment operator in policy YAML.
  Tenant admins have no ability to change a plan, create principals, or view
  individual operations without independently granted roles. Plan and
  policy updates change the existing global revision; drain active work first.
  Old revision work remains inaccessible and active retained entries can
  continue consuming capacity until cancelled by eligible worker or archived
  offline. Do not reuse tenant IDs for different organizations.
- All tenant quotas above are operational limits, not payment plans or legal
  billing assertions. No token-based billing enforcement, invoices, automatic
  payments, subscriptions, tax calculation or reconciliation are included.
- DBs remain single-host, unencrypted local storage; no independent
  DB instances, per-tenant encryption keys, row-filtered shared datasets,
  tenant-specific providers, personalized deployment or distributed HA.
- Document/table isolation inherits existing exact ACLs. Provision separate
  tenant documents/tables; never grant a shared table containing other tenants'
  rows to customers. Limit resources per deployment and verify access.
- Use TLS, body/request-rate limits, private DB/backup and service-only
  credentials. Only expose approved API endpoints. Non-model retrieval/SQL
  request rate is not metered by these plan counters; bound it at ingress.
- Counters are based on retained state. Do not delete current-period rows
  or rotate storage during a period if relying on these quotas/reports.
  The 20,000 retained tenant/day meter rows and existing global store caps
  require monitoring and offline archival. No distributed identity, usage
  event warehouse, reliable invoice ledger, independent auditor approval
  or self-service tenant administration yet.

## Validation

```sh
python -m unittest discover -s tests -p test_v34.py -v
```

Tests use synthetic tenants and credentials, real SQLite and deterministic
CrewAI, and synthetic model observations; no paid inference.
