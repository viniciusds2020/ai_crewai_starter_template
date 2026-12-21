# V4.2 — LLMOps, model evaluation and cost controls

CrewAI remains the execution engine. This version adds an opt-in, pinned
operator model/pricing profile, observed-cost brakes for governed SaaS jobs,
recorded model comparison and curated fine-tuning dataset preparation. No
new provider, hosted model, automatic model router, training or live inference
is invoked by this release.

## 1. Deploy a model/pricing profile

The default behavior is unchanged if STARTER_LLMOPS_PROFILE is unset. Cost
controls require enforced SaaS mode because that mode routes model generation
through the durable, exclusively locked job worker. Set the environment
variable to an operator-owned read-only JSON profile and use the same file in
API, job worker and process worker. In Compose, use the existing governance
read-only mount. Stop workers before changing model/pricing settings. The
queue pins the model, Ollama endpoint fingerprint and canonical pricing
profile fingerprint; changed configuration invalidates pending jobs.

Example (synthetic values only, not vendor prices):

    {
      "route": "ollama_chat/qwen2.5:7b",
      "artifact_revision": "candidate-2027-01",
      "input_micro_usd_per_mtok": 200000,
      "output_micro_usd_per_mtok": 400000,
      "max_job_micro_usd": 10000,
      "max_tenant_day_micro_usd": 50000,
      "max_deployment_day_micro_usd": 100000
    }

One micro-dollar is USD 0.000001. In the example 200000 micro-dollars per
million input tokens represents USD 0.20 per million tokens, and a 10000
micro-dollar job budget is USD 0.01. Prices are set by the operator from
contracts or an internal allocation for local compute; Ollama rates may be
zero for marginal token API charges, not total infrastructure costs.
Artifact revision is an operator label, not a verified weight checksum.
Pin and verify actual weights/quantization, model license and model server
deployment separately. Groq remains default; OpenAI remains local-mode only
under existing governance. This profile feature does not add paid fallback.

Run operator preflight. It rejects mismatched routes and malformed profiles.
Budget controls are initially off; for a safe migration begin on a clean UTC
day or reconcile all prior usage. Any earlier started job without the new
micro-dollar field counts as unknown for that day.

## 2. Observed-cost brakes (not a hard provider spending ceiling)

- Before a job's first generation, the worker computes remaining allowance
  from the configured job cap, tenant daily cap and deployment daily cap.
  All previously started retained jobs (including failed jobs, other
  principals and older policy revisions) are included.
- Integer micro-dollar calculations use reported input/output tokens and
  round upward per job. No prompt/output is stored by the cost meter.
- Before another Crew kickoff (including a retry or reviewer), observed
  spend must be below remaining allowance and usage must be complete.
  Failed unreported kickoffs are marked incomplete. The worker quarantines
  outputs that exceed the allowance or have unknown cost.
- A budget-blocked job becomes terminal failed (cost_budget); a new
  authorized submission can be made when budgets permit. A pre-call
  block records known zero cost. Actual cost of an over-budget job is
  retained where usage was reported.
- Unknown prior usage (including interrupted jobs) blocks further model
  work deployment-wide for the UTC starting day, rather than treating
  unknown as free. This can temporarily block other tenants; reconcile
  with provider billing. Do not delete jobs or edit costs to reset limits.
- UTC assignment is by job start. There is no provider-side reservation,
  maximum token generation guarantee or complete accounting of calls within
  a single Crew. Providers may bill failed/retried requests or other charges
  outside the recorded usage. Apply independent vendor-side controls.
  Infrastructure, retrieval, embeddings, Taxes, FX, fixed server rental,
  energy, and other services are not automatically priced by these estimates.
- Budgets follow retained SQLite history. After restoring a backup, missing
  historical spend is not reconstructable: keep model execution disabled
  until provider reconciliation and operational review. Do not use a fresh
  database to bypass cost controls.

Tenant administrator (existing saas_usage permission) can query
GET /v1/llmops/usage with X-API-Key. It returns today's known micro-dollar
estimate, known/unknown job counts, tenant limit and known remaining amount
(null if incomplete); no other tenant information or secrets. This endpoint
is not a bill, invoice, or deployment-wide readiness indicator.

## 3. Compare candidate models offline

Capture candidate and baseline answers with actual token counts and latencies
in a separate controlled evaluation environment; use identical golden cases
and corpus. Existing evaluation checks evidence, citation integrity,
abstention, phrase coverage and domain thresholds. The new comparison checks
baseline and candidate quality, maximum quality drop, estimated total cost
ratio and recorded latency p95 ratio. A passing report is an operator decision
aid, not automatic model promotion, endorsement of model quality or proof of
actual cost. Operator-provided measurements are not independently verified.

Run the **synthetic** example (recorded answers, not live model performance):

    python -m crewai_starter.llmops compare --dataset examples/evaluation/goldens.json --corpus examples/evaluation/corpus --gates examples/evaluation/gates.json --baseline-answers examples/llmops/baseline-answers.json --candidate-answers examples/llmops/candidate-answers.json --baseline-profile examples/llmops/baseline-profile.json --candidate-profile examples/llmops/candidate-profile.json --thresholds examples/llmops/thresholds.json

Exit 0 = pass, 1 = gate failure, 2 = invalid input/execution. Supply --report
with a new filename to write the aggregate report; CI runs the synthetic
comparison alongside the existing evaluation. Evaluation and dataset tools
must run in a separate local trust domain, not in enforced/SaaS production.

## 4. Prepare supervised fine-tuning (SFT) data

Use curated synthetic or appropriately licensed public records, with explicit
training approval and provenance. Do not export client documents, secrets,
proprietary datasets, job histories or conversations. The lightweight
pattern check rejects some obvious emails, credential-like strings and CPF
patterns, but is not anonymization, exhaustive DLP or license verification.
A human must review every record for confidentiality, licensing, consent,
accuracy and suitability. The operator confirmation flag attests to that review.

    mkdir -m 700 /path/to/private-training
    python -m crewai_starter.llmops prepare --dataset examples/llmops/training.json --destination /path/to/private-training/run-001 --curation-confirmed

Output: train.jsonl and validation.jsonl in chat messages format, plus a
SHA-256 manifest. The group-aware deterministic split avoids splitting
related examples in the same declared group; normalized repeated instructions
are rejected. The actual fraction depends on group sizes. The operator must
group related/near-duplicate samples correctly and keep an independent held-out
test set. Existing output directories are never intentionally overwritten.

Use these files with a separately selected compatible SFT/LoRA training stack,
verify the model's license and run independent validation. Import or deploy
the resulting compatible model in the private Ollama server separately,
select its model tag and revision in the model profile, then validate and
manually approve promotion. No fine-tuning engine, GPU provisioning,
quantization, model upload or automatic promotion is implemented.
