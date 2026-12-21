# V4.1 — Enterprise integrations

Five deliberately narrow vendor actions are available through native CrewAI
Flow, the existing process worker, REST and proposal-only MCP. Disabled by
default. No vendor network request occurs during proposal, preview or approval.

| Destination kind | Operation | Destination bound in policy |
| --- | --- | --- |
| gmail_draft | Create Gmail draft, never send | Recipient; dedicated delegated mailbox token |
| outlook_draft | Create Outlook draft, never send | Recipient; dedicated delegated Graph mailbox token |
| teams_message | Post plain-text channel message, only after approval | Team and channel IDs |
| hubspot_task | Create a TODO task | CRM owner ID |
| odoo_order_count | Read aggregate number of sales orders in a selected state | Odoo 19 SaaS origin and database |

No arbitrary REST method, URL, headers, attachments, email send, automatic
routing to external services, or unbounded record retrieval. The current Odoo
connector supports a single HTTPS Odoo SaaS subdomain and fixed method; SAP,
other ERPs and custom Odoo hosts are not implemented. This is a pilot, not a
complete enterprise integration suite.

## Security and configuration

1. Copy and adapt [example policy](../examples/integrations/policy.yaml). It is
   an enforced-mode example; for SaaS production, add reviewed tenant plans
   as in [SaaS](saas.md). Replace all synthetic destination identifiers.
2. Assign distinct requester (role integrator) and human reviewer (role
   integration_reviewer) identities. Each destination grant specifies exact
   principal lists; the lists cannot overlap. Never share reviewer keys with
   an agent, MCP client or unattended job.
3. Obtain separate vendor credentials for dedicated least-privilege accounts
   and per-destination/tenant isolation. Store tokens in the deployment secret
   manager/environment, never in policy, examples, user request or Git.
   APIs expect pre-provisioned access tokens or service API keys. OAuth consent,
   refresh, account binding verification and secret distribution are operator
   responsibilities, not implemented OAuth flows. Restrict egress and
   service accounts, and review vendor-side scopes and data residency.
   A credential reference cannot be reused in the policy; identical token
   values are rejected at execution. Different tokens could still represent
   the same vendor account; operators must ensure actual account isolation.
4. Stop writers and back up the V4.0 stores before updating. Keep the database
   trust mode unchanged. Set STARTER_INTEGRATIONS=on, governance enforced,
   and add processes to STARTER_REQUIRED_WORKERS. Use a private, service-owned
   0700 directory and 0600 SQLite files. Run python -m crewai_starter.ops init,
   start the process worker, then check preflight and /ready.
   The existing process-worker lock protects integration execution; no extra
   queue or worker is required. Each iteration handles at most one process
   transition and one integration action.
5. Config changes (policy revision or access token change) invalidate
   outstanding approval; rotating short-lived OAuth access tokens requires
   a new proposal/review after reconciliation. Readiness checks credentials
   syntactically, not actual provider authorization.

Vendor-specific references and least-privilege setup:

- [Gmail draft create](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts/create):
  delegated gmail.compose scope permits draft creation (and sending at the
  vendor level; this application exposes no send operation).
- [Graph message create](https://learn.microsoft.com/en-us/graph/api/user-post-messages):
  delegated Mail.ReadWrite for the configured mailbox.
- [Graph channel messages](https://learn.microsoft.com/en-us/graph/api/channel-post-messages):
  delegated ChannelMessage.Send and authorized channel membership; use only
  human-readable business messages, not logs.
- [HubSpot task creation](https://developers.hubspot.com/docs/api-reference/legacy/crm/activities/tasks/guide):
  private app/access token with the required task permissions in that portal.
- [Odoo 19 JSON-2](https://www.odoo.com/documentation/19.0/developer/reference/external_api.html):
  dedicated API key and record rules for read-only sale.order access.
  External API availability depends on the Odoo plan and database model.

## Request lifecycle

    pending_review -> approved -> executing -> completed
                   -> rejected                -> unknown
                                              -> failed (before dispatch)

Requester uses REST or MCP. Use the configured requester key in X-API-Key.
Example JSON is [proposal.json](../examples/integrations/proposal.json).

| Method | Route | Role |
| --- | --- | --- |
| GET | /v1/integrations/catalog | integrator |
| POST | /v1/integrations/requests | integrator |
| POST | /v1/integrations/requests/status | integrator |
| GET | /v1/integrations/review/pending | integration_reviewer |
| POST | /v1/integrations/review/preview | integration_reviewer |
| POST | /v1/integrations/review/decision | integration_reviewer |

Status and preview use {"request_id":"<id>"}. The reviewer opens the pending
queue, inspects the exact payload and target, then submits request_id,
review_digest (from preview) and decision ("approve" or "reject").
Approval is asynchronous; the worker reauthenticates both principals and
checks the policy revision and credential fingerprint before a single
external attempt. The Flow carries only an opaque request identifier,
not the payload or secret. No model call occurs. The reviewer is responsible
for authorizing the actual content and ensuring it contains no unauthorized
customer data; avoid secrets and personal information in proposals.

MCP exposes get_integration_catalog, propose_integration and
get_integration_status only. No review or execute MCP tool; Jarvis can propose
but cannot approve. Integration requests are not yet an automatic task type
inside Jarvis missions or process graphs. Use the MCP/REST bridge explicitly.

## Durability, accounting and recovery

- Event ID is unique per tenant/requester and identical repeats return the
  prior state. A modified payload under the same event ID conflicts.
- Maximum 25 proposals per tenant per UTC day and 1,000 retained globally.
  These are additional fixed integration limits, not billable SaaS metering.
- Store minimal result (external object ID or integer count), sanitized error,
  exact proposal/target and reviewer identity. No raw provider response or
  token is stored. Payloads are tenant data; protect SQLite backups.
- No redirects, proxy environment, automatic retries or paid model calls.
  Transport errors, unexpected responses and worker interruption produce
  unknown. Staff must reconcile with the actual vendor before creating a new
  proposal. This is at-most-one attempt per retained request, not an
  exactly-once guarantee: remote success with local failure is possible.
- The V4 backup includes the integration table in jobs.sqlite3. **Before
  starting any worker after restoring an older backup**, stop all writers and
  run python -m crewai_starter.ops integration-quarantine --offline-confirmed
  on the restored DB. This marks pending/approved/executing items unknown.
  Reconcile with vendors before resubmitting; events admitted after a backup
  may not exist in restored state. Never blindly replay external actions.
- Current worker recovery handles interrupted executing rows conservatively.
  No automatic re-execution. Policy revision changes hide old requests from
  regular API access; the operator reconciles historic records offline.

## Validation

The test suite uses synthetic policies, private temporary SQLite stores and
HTTP mock transports for all five vendor requests. No customer account is
connected and no external write is made in tests. Before rollout, connect
sandbox accounts, validate OAuth scopes/expiry, payloads, response contracts,
permissions, vendor-side audit and backup restore. Actual customer integrations
and high availability remain separate deployment work.
