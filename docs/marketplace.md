# V4.7 — Agent Marketplace

A controlled catalog of reusable Data-Flow solutions built from existing
CrewAI job templates, deterministic automation rules and process nodes.
No additional model or execution runtime. Publication is **operator only**.
Marketplace is off by default and requires the V4.6 governed workflow builder.

## Setup and publish

```dotenv
STARTER_GOVERNANCE_MODE=enforced
STARTER_SAAS_MODE=on
STARTER_PORTAL=on
STARTER_WORKFLOW_BUILDER=on
STARTER_MARKETPLACE=on
```

Initialize the existing private state and check readiness. All marketplace
tables live in the same jobs SQLite database and backup. The catalog starts
empty; the eleven repository example packages are **not** automatically
published. The operator reviews and publishes selected packages deliberately.

```bash
python -m crewai_starter.ops marketplace-publish --file examples/marketplace/administrativo.json
python -m crewai_starter.ops marketplace-publish --file examples/marketplace/triagem-juridica.json
python -m crewai_starter.ops preflight
```

Package fields are slug, sequential integer version (1–100), title, summary,
category, audience and 2–12 blueprint nodes. An audience is either explicitly
all governed tenants or an exact tenant allowlist, optionally restricted
further by governed plan codes. Example packages explicitly permit all tenants;
adjust audience before publication for real customers. Tenant IDs and plan
codes are validated against the operator-owned policy when publishing.
The public customer catalog never exposes other customers' audience grants.
Do not put confidential information in package titles, summaries or identifiers.

An automation node specifies only an existing rule and forward connection;
an agent node specifies only an existing CrewAI job template and connection.
No real records, agent topic text, prompts, credentials, files, code, external
URLs or connector destinations are permitted as node configuration. Publication
validates the graph by compiling ephemeral synthetic bindings. No execution
or model call occurs. The package hash pins the serialized release; this is
an integrity fingerprint, not a third-party digital signature.

Publication is idempotent for the same release and exact package; changing a
published release requires a new sequential version. To retire a version:

```bash
python -m crewai_starter.ops marketplace-retire --slug administrativo --version 1
```

Retirement hides the release and blocks new installations. Already installed
private workflows remain native governed workflows and can still run; to
revoke access to those workflows use the existing governance boundary.
Retired releases cannot be overwritten/reactivated. Publish a new version.
There is no auto-upgrade or automatic deployment.

## Customer workflow

1. Log in to `/portal` with `automation` permission and open **Marketplace**.
   Search the visible solutions by category/title/summary, select a version
   and inspect its graph. An agent solution additionally needs `generate`
   and a tenant with model processing allowed; unavailable solutions cannot
   be installed.
2. Enter **your own** typed records for each automation and a topic for each
   agent step; no real data comes from the published blueprint. The browser
   installation form accepts one record per automation; API bindings accept
   the existing 1–100 records, and the workflow builder can edit more later.
   The server requires exactly one binding per configurable step. It
   prohibits changing the published workflow rule or agent template during
   installation. Existing topic screening and governance checks still apply.
3. Confirm installation. It atomically creates a private V4.6 workflow
   version 1, and a release/version/fingerprint/install link. There is no
   agent generation, process admission, automation quota reservation,
   billing charge or external action at installation. Use the editor to
   review and change the private copy, save a new version or explicitly run.
4. Existing V4.5 billing and quotas apply only when executing the native
   process/agent/automation. Listing access and installation themselves are
   not charged. Retried installation with the same event ID and bindings
   returns the original version, even after retirement; changed inputs
   require a new event ID. The browser retains the event ID until success
   or navigation. Check installation history after a lost response.

## API

All customer routes use existing `automation` authorization; tenant and
principal come from the authenticated context, never request parameters.

| Method | Path | Request |
|---|---|---|
| GET | /v1/marketplace/catalog | — |
| POST | /v1/marketplace/detail | {slug, version} |
| POST | /v1/marketplace/install | {slug, version, event_id, bindings} |
| GET | /v1/marketplace/installations | — |

Example installation body for **administrativo** version 1:

```json
{
  "slug": "administrativo",
  "version": 1,
  "event_id": "install-admin-1",
  "bindings": [
    {
      "kind": "automation",
      "step_id": "intake",
      "automation": {
        "batch": {
          "workflow": "document_intake",
          "records": [
            {"record_id": "my-record-1", "category": "legal", "metadata_complete": true}
          ]
        }
      }
    }
  ]
}
```

Agent packages also require a binding with `kind: "agent"`, `step_id` and
`topic`. No model, tool or execution settings can be passed.

## Examples and lifecycle

| Example package | Category |
|---|---|
| triagem-juridica | Legal |
| manual-tecnico | Technical manuals |
| conciliacao-financeira | Deterministic finance |
| financeiro-analitico | CrewAI finance |
| qualificacao-leads | Commercial |
| administrativo | Administration |
| arquitetura-ia | Architecture |
| gestao-projetos | Projects |
| conteudo-marketing | Marketing drafts |
| qualidade | Quality |
| resumo-documentos | Knowledge and summaries |

Agent examples run only on the "all_ready" route; other outcomes follow
review and conclusion, not model dispatch. All generated agent results
continue to require the existing job review. Marketing packages do **not**
post to social networks. Document identifiers are structured automation
inputs, not uploaded documents or automatic retrieval references; actual
knowledge retrieval uses the existing governed knowledge source and topic.

Marketplace preserves the existing principal and policy-revision ownership;
policy revisions invalidate access to previous installations and designs as
in V4.6. Catalog publication scope is independent of a private tenant's
workflow records. Releases and install links are bounded (200 releases,
5,000 installation records, 32 KiB package input); native workflow limits
also apply. Operator reports are persisted in private SQLite, not a separate
cryptographically immutable audit service. Do not delete or restore stale
state without reconciliation.

No third-party developer uploads, public storefront, automatic purchases,
commission settlement, dynamic connector registry or agent prompt editor.
Only operator-curated, explicitly entitled native blueprints are supported.
Validate external browser layout and interaction during deployment.
