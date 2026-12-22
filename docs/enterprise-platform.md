# V5.0 — Data-Flow Enterprise Agentic AI Platform

V5.0 consolidates the earlier native CrewAI digital workforce, knowledge,
deterministic flows, governed SaaS access, workflow builder, marketplace,
commercial statements, operational objectives and incidents. Jarvis remains
the native typed mission coordinator; the command center is a **read-oriented**
management layer, not an autonomous super-agent.

## Reference architecture

```mermaid
flowchart TD
  U[Client portal or authenticated REST] --> G[Enforced governance and tenant plan]
  G --> J[Jarvis typed mission coordinator]
  G --> C[Enterprise command center]
  J --> A[Native CrewAI crews]
  J --> P[Deterministic CrewAI flows and process worker]
  A --> K[Authorized knowledge and model provider]
  A --> DB[Private SQLite state]
  P --> DB
  DB --> O[Operational objectives and incidents]
  DB --> B[Commercial statement ledger]
  C --> DB
  C --> O
  C --> B
  H[Trusted host operator] --> F[Enterprise portfolio CLI]
  F --> C
  O --> N[Configured notification outbox]
```

No new model provider or database is required. Existing queues, approvals,
budget limits, security boundaries and billing semantics remain unchanged.

## Configure

Use enforced governance and SaaS. Copy the synthetic
`examples/command-center/profile.json` to the operator-controlled read-only
governance directory and adapt it to your own tenant policy:

```dotenv
STARTER_COMMAND_CENTER=on
STARTER_COMMAND_PROFILE=/app/governance/command-profile.json
STARTER_PORTAL=on
```

Every active policy tenant needs one account in the profile. Unknown or
duplicate accounts and duplicate contract references fail validation. A
contract reference is an internal opaque identifier, not the actual signed
contract or an authorization control. Account stage (evaluation, pilot,
service, paused) is commercial metadata only; changing it does **not** enable
or disable service. Change the governed tenant plan through the existing
operator procedure for access control. Do not reuse tenant IDs.

The account checklist is an explicit operator attestation, initially false.
Use it after contract review, permission/data review, acceptance tests,
rollback exercise and assigning a support owner. Required features are
checked for configured flags, not proven uptime. The checklist is complete
only when all attestations are true, stage is pilot/service, policy active,
required flags configured, and the billing cycle open when explicitly required.
It is an onboarding aid, not a production certification. No new customer
records, signatures, payments, invoices or tax documents are created.

Run the existing `python -m crewai_starter.ops init` then preflight. V5.0
adds no persistent command-center tables or schema migration. The private
stores, current policy, and existing feature configurations remain the
sources of truth. Profile changes are operator-owned; do not edit them
during running evaluations.

## Client experience

* `GET /v1/command-center/catalog`: authenticated identity capability
  catalogue and applicable Jarvis specialists. Shows capability and
  configuration/plan hints, not authorization to run; the native API applies
  all checks independently. Knowledge/graph/data remain available via native
  interfaces, not new portal actions.
* `POST /v1/command-center/dashboard` with `{"days":7}` (1/7/30): own tenant
  dashboard, requires saas_usage (admin/auditor). No tenant parameter accepted.
* Portal: **Central Jarvis** and **Catálogo de capacidades**.
* Recommendations are fixed, deterministic rules pointing to review of
  incidents, objectives, approvals, billing cycle and checklist. The user
  makes decisions. No job is submitted, restarted or replayed, no notification
  dispatched and no model called merely by viewing the dashboard.
* Retained job, process, mission, schedule, trigger and workflow counts are
  current states, not historical time-series or productivity gains. Mission
  dispatched means delegation, not completion. Workflow-run mappings reflect
  admissions rather than success. Automation reservations are month-to-date,
  not confirmed successes. Zero is used only for known empty counts; missing
  sources are null/partial/unavailable. SLO windows reuse V4.8 semantics.
* The current commercial statement is an estimate if open; payment status
  remains not processed. The customer does not see internal contract
  references, model costs, FX, other tenants, deployment-wide state or raw
  work payloads.

## Data-Flow operator portfolio

Trusted host CLI only:

```sh
python -m crewai_starter.ops enterprise-portfolio --days 7
# Docker version:
docker compose exec -T api python -m crewai_starter.ops enterprise-portfolio --days 7
```

Returns each registered account (including inactive accounts), internal
contract reference, governance state, checklist, retained work, SLOs,
recommendations, current UTC-month statement and known model cost from the
existing billing ledger. Also returns native deployment preflight and portfolio
coverage counters: number of statement accounts, open statements, accounts
with known model costs in BRL and accounts with complete model costs.
Totals sum only those observed statements/costs, and null means no known
amount. No USD conversion uses live FX. Statement totals are neither
collected revenue nor profit; model cost is only one part of COGS. No
automatic decision to change plans, pricing or contract stage is made.
Keep operator output private; never expose this command through customer HTTP.

Reads are scoped by parameterized exact tenant IDs, aggregate metadata only.
Work and billing use existing read-only SQLite connections with private
state/mode checks; operational reports reuse the native V4.8 reader (which
may initialize aggregate tables). Sources are read separately, so no atomic
cross-store snapshot is promised. The reference timestamp is UTC; if an SLO
report crossed a calendar-day boundary it is marked unavailable. A failed
source returns a fixed unavailable indicator without raw exception details.

## Pilot deployment acceptance

1. Start with a dedicated synthetic tenant and unique secrets, private state,
   read-only governance, HTTPS ingress and backups. Follow [production](production.md).
2. Test tenant-specific retrieval, data classification, model routing,
   mission approval, process approvals, and denied cross-tenant access.
3. Configure only required integrations and notification destinations; test
   them with synthetic records and validate external outcomes independently.
4. Open the billing cycle if required; validate meter and cost coverage.
   Use [billing](billing.md) for commercial statements and limits.
5. Schedule operational samples, incident scan and delivery; use external
   uptime monitoring and verify alert reception. See [operations](operations.md)
   and [incidents](incidents.md).
6. Perform load and outage testing on the intended VPS, test restore including
   identity purge and integration/incident quarantine as applicable. Verify
   rollback and service owner. Record real acceptance results before setting
   the operator attestations.

This is a reference single-host platform for staged pilots, not a certified
high-availability or compliance product. SQLite quotas and rotation, backup
requirements, model-dependent quality and external provider configuration
still apply. Existing functionality remains available when the new command
center is off. No live production deployment is performed by this release.
