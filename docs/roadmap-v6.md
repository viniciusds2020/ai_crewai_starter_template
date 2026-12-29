# Roadmap — Data-Flow Enterprise Agentic AI Platform (V5.5–V6.0)

Baseline: v6.0.0, bounded governed pilot admission. See [pilot manual](enterprise-pilot.md). See [process intelligence manual](process-intelligence.md). See [supervisor manual](multi-agent-supervisor.md). See [conversation](conversation-studio.md), [integration](integration-studio.md) and [sandbox](automation-sandbox.md) manuals for implemented scope; later milestones remain planned.

## Product direction

Enable small and medium businesses to describe their business process in natural language, refine it with Jarvis, test it, approve it and deploy a governed service. Keep native CrewAI agents, crews and Flows, the existing durable orchestration, tenant isolation, cost controls, versioning and explicit authorization. Avoid a competing execution engine.

## Milestones and acceptance gates

- [x] **V5.5 — Conversational Automation Studio:** persisted, tenant-scoped conversation drafts; iterative clarification of inputs, outputs, exceptions, approvals and operational constraints; proposal diffs; explicit compilation into native workflows. Acceptance: a multi-turn refinement can be reviewed and saved without executing or inventing records.
- [x] **V5.6 — Integration Studio:** catalog of existing and new allowlisted connectors (email, webhooks, CRM/ERP and approved data sources), typed request/response mappings, tenant-scoped credential references, least privilege, idempotency, approval and destination validation. Acceptance: dry-run first, no credentials in prompts or code, and no external side effect without the configured authorization.
- [x] **V5.7 — Automation Sandbox:** synthetic fixtures, dry runs, scenario tests, expected outputs, exception routes, cost estimates and explicit promotion between draft/test/published versions. Acceptance: tests cannot create production side effects; publication requires a reviewed test report, with rollback documented.
- [x] **V5.8 — Multi-Agent Supervisor:** independent specialist validation of proposed workflows, outputs and evidence, structured recommendations and bounded retries; escalate uncertainty to a human. Acceptance: supervisor cannot grant permission, override approvals or silently retry side effects.
- [x] **V5.9 — Process Intelligence:** process execution history, bottlenecks, error/review rates, latency and known model cost by version, recommendations and opt-in improvements. Acceptance: metrics respect tenant scope; changes are proposed, tested and approved, never deployed automatically.
- [x] **V6.0 — Autonomous Enterprise Platform:** unify conversational design, knowledge, managed integrations, CrewAI digital workforce, sandbox, governance and observability for staged SME pilots. Implementation: bounded exact-version pilot admission, independent approval, evidence references, expiry, run caps and operational onboarding. Live acceptance (provider tests, isolation, recovery, budget, incident handling and availability objectives) remains an operator/customer validation gate before commercial production.

## Release policy

Preserve compatibility and use opt-in features. Each milestone should include tests (including denied operations and tenant isolation), a manual, rollback/migration instructions and CI review. No live provider, load, security assessment or high-availability claim without evidence. SaaS deployments need backup/restore, operational monitoring, privacy review and real cost validation before customer production.

Next: after merge and CI, release V6.0.0; run a real controlled pilot, record acceptance evidence, then prioritize hardening and commercial onboarding by measured outcomes.
