# V4.3 — Portal SaaS Data-Flow

The portal is a first-party browser client of the existing FastAPI service. CrewAI
remains the orchestration framework. Workers, safeguards, storage and user
permissions are unchanged.

## Enable for a controlled pilot

1. Configure enforced governance and SaaS tenant plans as in
   [SaaS policy example](../examples/saas/policy.yaml). Create individual,
   distinct principal keys outside version control. Do not use model API keys
   as client keys.
2. Set `STARTER_GOVERNANCE_MODE=enforced`, `STARTER_SAAS_MODE=on` and
   `STARTER_PORTAL=on` (default off).
3. Configure state volume, model gateway and the required jobs, processes and
   triggers workers following the existing V4.0 deployment guide. Optionally
   configure V4.1 integration grants and independent reviewers.
4. Run production initialization and readiness checks before exposing the
   existing reverse proxy. Open `https://your-domain/portal` using the same
   origin as the API. No Node build or CDN is required.
5. Issue each client only the principal key and permissions necessary.
   Rotate keys at the operator-managed policy/credential boundary.

## Views

| View | Capability | Scope |
|---|---|---|
| Overview | identity | Visible modules and accessible counts |
| Workforce | automation | Up to six guided tasks, mission proposal and decision |
| Jobs | generate | Submit, preview, approve/reject, cancel queued jobs, released output |
| Automation | automation | One record per form; document, invoice or lead rules |
| Processes and schedules | automation | Guided automation/approval/end flow, one-shot agenda, list and monitor/cancel |
| Integrations | integration_request / integration_review | Own requests, approved destinations, independent exact proposal review |
| Plan and usage | saas_usage | Configured plan and tenant counters, partial model cost and optional daily LLMOps budget |
| Audit | audit | Existing API audit summary |

The portal uses the role-derived capability set only to present navigation;
the existing API reauthorizes every operation. Lists preserve the existing
principal/revision ownership rules. The new GET `/v1/integrations/requests`
returns at most 100 own request summaries, never credentials or proposal
bodies. A reviewer sees only separately granted pending requests.

## Security and limitations

Static assets contain no tenant data; they are deliberately accessible
without credentials when enabled. All API data is keyed and non-cacheable.
The principal key is held only in page memory and discarded on logout or page
departure. No cookie or browser storage is used by the application; browser
extensions/password managers are outside its control. Use HTTPS, trusted
devices, a strict same-origin deployment, access logging without auth headers,
and key rotation. CSP prohibits inline scripts, third-party content and
framing. All dynamic content is assigned as text, not evaluated as HTML.
Never grant a combined requester/reviewer role to avoid segregation duties.
A viewer cannot override server approval, ownership, quota or pricing rules.

This is a pilot portal using manually issued principal keys, **not** an
identity provider, self-service onboarding, payment processing, invoice
generation, or a visual workflow designer. Use existing APIs for bulk
automation, recurring schedules and arbitrary allowlisted process graphs.
Data delivery and actual model availability depend on deployed workers and
provider configuration. The UI does not retry mutations automatically. If a
connection fails, inspect the list before resubmitting; mutation types
without server idempotency (jobs, one-shot schedules, direct automation)
can duplicate if resubmitted. Mission/process/integration event IDs may be
reused to recover an existing request per server rules.

V4.4 optionally adds corporate SSO, a tenant member directory and browser
session revocation. The key-based path described above remains available;
SSO uses an HttpOnly session cookie instead of a browser-held principal key.
See [identity setup](identity.md).

V4.5 optionally adds a **Cobrança** view for each tenant with fee, included
units, measured overages and commercial statement. See [billing setup](billing.md).

V4.6 adds the optional **Editor de fluxos**, with saved versions, visual
connections and explicit execution through the existing process worker.
See [workflow builder](workflow-builder.md).

V4.7 optionally adds **Marketplace**, an operator-curated catalog whose
solutions install as private versioned workflows with tenant-supplied
inputs. See [marketplace](marketplace.md).

### V4.9 — Incidentes

Tenant administrators and auditors can view the latest incidents for their
own tenant when the optional incident engine is enabled. Only tenant admins
can acknowledge an open incident. Recognition does not indicate recovery;
resolution requires sufficient passing evaluations. Deployment-level incidents
and notification destinations remain operator-only. See [incident guide](incidents.md).

### V5.0 — Central Jarvis and Catálogo de capacidades

The optional [enterprise command center](enterprise-platform.md) adds an own-tenant
executive dashboard for tenant admins/auditors, and a capability catalogue for
authenticated identities. Portal links never grant additional API powers.
Internal contract references and model-cost portfolio totals are operator CLI
only. All recommendations are review prompts, not automatic executions.
