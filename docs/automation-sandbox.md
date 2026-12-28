# V5.7 — Automation Sandbox (Process Testing & Simulation Studio)

The sandbox runs **synthetic** fixtures on the existing immutable saved workflow
graph and uses the same pure decision rules and branch predicates as production.
It never kicks off a CrewAI Flow, calls an LLM, invokes connectors, queues jobs,
reserves billing, approves real actions or creates production processes.
Production still runs through the native CrewAI architecture and queue.

## Configuration and rollout

Back up state offline. Enable enforced SaaS governance, the workflow builder and:
```dotenv
STARTER_WORKFLOW_BUILDER=on
STARTER_AUTOMATION_SANDBOX=on
```
Rebuild containers; run `python -m crewai_starter.ops init` before starting API
and workers; check preflight/readiness. Enabling the flag immediately requires
published evidence for **new runs via /v1/workflows/run** (including portal saved
workflows). Prior queued processes continue and exact event retries return the
existing run. Low-level process, automation, integration and other APIs retain
their existing authorization and are not covered by this publication gate.
Restrict alternate APIs operationally if a deployment requires this gate for every
production action. Disabling the flag restores older workflow admission behavior;
it is an operator-controlled compatibility rollback, not a way to bypass review.

Use an automation principal and a separate same-tenant tenant_admin principal
(the latter has sandbox_review). Policy revision changes invalidate prior scoped
reports and publications. Never simulate confidential production data.

## Procedure

1. Save a workflow; open **Sandbox de automações** and select an exact version.
2. Create up to 16 scenarios. Enter the expected ordered step IDs, terminal
   status and ready/review/blocked counts for each visited automation. Select a
   deterministic synthetic fixture for each automation (ready, review, mixed,
   blocked for lead triage only), and explicit simulated outcomes for every
   approval and agent. The invoice fixture honors the saved tolerance.
3. Run tests. A passing report needs every scenario's expected path, terminal
   state and result counts to match; every step and both outcomes of every
   branch, both approval decisions, all three agent outcomes and at least one
   completed scenario must be covered. Infeasible branches or suites requiring
   more than 16 scenarios cannot be published with this gate; simplify the graph.
4. Check simulated results, coverage gaps and optional hypothetical cost based on
   assumed BRL cents per reached agent job. Real token usage, latency, tool costs,
   model quality and provider charges are unknown. No real money is spent.
5. Explicitly send a passing report for review. A distinct same-tenant admin
   reviews the exact evidence digest and can publish or reject. Publishing
   replaces the previous published version without executing anything. A reviewer
   can revoke publication to block new saved-workflow runs. To roll back, test the
   earlier immutable version again and publish its new report; already queued
   work must be reconciled separately via existing process controls.

## API

- GET /v1/sandbox/reports; POST /v1/sandbox/detail {report_id}
- POST /v1/sandbox/run {workflow_id,version,event_id,scenarios,assumed_agent_job_brl_cents?}
- POST /v1/sandbox/request-review {report_id}
- GET /v1/sandbox/review/pending
- POST /v1/sandbox/review/detail {report_id}
- POST /v1/sandbox/review/decision {report_id,digest,decision: publish|reject|revoke}

Each scenario has name, fixtures keyed by automation step ID, approvals
(approve/reject), agents (approved/rejected/failed), expected_path,
expected_status and expected_results {step_id:{ready,review,blocked}}.
Reports contain only synthetic fixture evidence, IDs, checks, hashes and
hypothetical estimates; not real workflow records, prompts or credentials.
Reports are immutable evidence with mutable review status; exact event replay
is idempotent. Limits: 50 reports per owner/policy revision, 1000 global,
32 MiB body storage, 16 scenarios/report. Budget exhaustion fails closed.
No external network, production queue, integration or model evaluations are
performed. The publication gate is not live acceptance validation or a security
assessment; synthetic tests do not verify real embedded workflow data. Retest
after rule changes (bump ENGINE_VERSION on semantic changes), and validate
with real sandbox accounts before commercial operation.
