# V5.8 — Multi-Agent Supervisor

A supervised advisory case binds to the exact immutable V5.7 synthetic report.
Three independent native CrewAI jobs (quality, governance, operations) use the
existing metered job queue and tool-free specialist Crews. They receive only
numeric/boolean aggregate evidence and fixed limitation labels: no record IDs,
customer data, raw workflows, topics, prompts or credentials. Structured findings
reference coverage, checks, simulated outcomes, hypothetical cost or limitations.
These are AI recommendations, not factual verification or a security audit.

## Enable and operate

Back up state offline, rebuild, run `python -m crewai_starter.ops init` and
preflight before starting API/worker. Enforced SaaS, workflow builder, sandbox,
model-processing permission and the existing job worker/model credentials are
required. Configure existing quotas and billing/cost budget. The flag is off by
default.
```dotenv
STARTER_WORKFLOW_BUILDER=on
STARTER_AUTOMATION_SANDBOX=on
STARTER_MULTI_AGENT_SUPERVISOR=on
```
Use an automation + generate principal; a distinct same-tenant tenant_admin
(sandbox_review) handles the consolidated review.

1. Run a sandbox suite (passing or failing). Open **Supervisor multiagente** and
   select a report. Explicitly confirm admission of three paid advisory jobs.
   All three are admitted atomically; if quotas fail, none are queued. One case
   per report and policy revision; retries of the same event are idempotent.
2. Let the existing job worker execute. Accept or reject each structured
   recommendation using the native human job review. Accepting a recommendation
   only releases that advisory output; it does not approve a workflow.
3. If a job fails, is cancelled or is rejected, explicitly request at most one
   new attempt per role. A new attempt may incur additional cost, even after an
   uncertain paid failure. No automatic retry; existing budgets and quotas apply.
4. After all three jobs are terminal, submit the consolidated analysis.
   Deterministic synthesis escalates missing outputs, failed sandbox coverage,
   high-severity findings or specialist escalation. Other recommendations
   request revision or human review. The consolidated snapshot is immutable and
   records all job attempts and observed usage; estimates remain estimates.
5. A separate tenant admin acknowledges the exact digest or requests changes.
   Neither action changes the design, grants permissions, invokes connectors,
   overrides approvals, publishes, or creates a real process. Use the native
   editor, re-test and request normal V5.7 publication separately.

## API

- GET /v1/supervisor/cases; POST /v1/supervisor/create {report_id,event_id}
- POST /v1/supervisor/detail {case_id}
- POST /v1/supervisor/retry {case_id,specialist,event_id,confirm_paid_retry:true}
- POST /v1/supervisor/request-review {case_id}
- GET /v1/supervisor/review/pending; POST /v1/supervisor/review/detail {case_id}
- POST /v1/supervisor/review/decision {case_id,digest,decision:acknowledge|request_changes}

The jobs API exposes typed specialist results but cannot directly admit the
reserved template; it only accepts native job review/cancel by the owner.
Maximum 250 cases globally, 20 per owner/policy revision, 3 specialists and at
most 2 attempts each. Existing job retention/quotas still apply. Review counts
toward the existing active-job quota until approved/rejected. Handle open cases
before disabling the feature; queued supervisor jobs fail closed when disabled,
not replayed on uncertain delivery. Policy revision changes invalidate access.
Re-enable or restore prior version only after reconciling the existing queue.
No live LLM, cost accuracy, load or independent security validation is claimed
by automated tests. This supervisor is advisory, not a required publication gate.
