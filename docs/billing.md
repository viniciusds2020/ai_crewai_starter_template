# V4.5 — Billing, subscriptions and monetization

Controlled pilot billing, **off by default**, for enforced SaaS deployments.
No actual charge, payment provider, payment link, invoice/NFS-e issuance, tax
calculation, card storage, contract acceptance, or automatic renewal. The
operator is responsible for agreed commercial terms and invoicing outside the
platform. Values are integer BRL cents. The example pricing is illustrative,
not an actual price recommendation or live exchange rate.

## Configuration and enrollment

1. Configure existing tenant policies and plans, service keys, jobs database
   and workers. Copy [pricing example](../examples/billing/pricing.json) to an
   operator-managed file. Each tariff code must match a governed plan code.
   If the plan defines a monthly fee, it must match the tariff. Do not use
   customer-supplied pricing. The existing plan quotas remain hard operational
   limits; included units are commercial allowances, not quota increases.
2. Set `STARTER_GOVERNANCE_MODE=enforced`, `STARTER_SAAS_MODE=on`,
   `STARTER_BILLING=on`, and `STARTER_BILLING_PRICING=/app/governance/pricing.json`.
   Run normal operator initialization before opening periods.
3. Open an explicit cycle for every active tenant **before** serving metered
   work. Use the intended UTC month, e.g.:
   
   ```bash
   python -m crewai_starter.ops billing-open --tenant demo_a --period 2027-01
   python -m crewai_starter.ops billing-open --tenant demo_b --period 2027-01
   python -m crewai_starter.ops preflight
   ```
   
   Only current or next UTC month can be opened. Preflight requires the
   current cycle for every active tenant. Opening snapshots the tariff in
   SQLite; repeating the command is idempotent and cannot change it. No
   retroactive import; late enrollment charges the configured full monthly fee
   and meters only operations after enrollment. Arrange activation before
   the cycle begins. Open next month in advance via the operator CLI.
4. Keep billing enabled consistently across API and workers. Disabling with
   an open current cycle blocks metered work instead of silently losing
   billable usage. Operations before initial enrollment are not reconstructed.
   Do not change plan codes or configured monthly fees mid-cycle: new
   metered work is blocked if they conflict with the snapshot. Change prices
   in the operator catalog for future unopened cycles, not historical ones.
   The existing policy revision semantics also apply to agents and processes.

## Metering

| Unit | Metering point | Semantics |
|---|---|---|
| Agent jobs | atomic worker claim of a current authorized job | Each started attempt counts once, including failure/interruption or pre-model failure. Queued cancellations and stale revoked jobs do not count. |
| Automation records | existing quota reservation transaction | Each attempted record counts once for that reservation, even if execution later fails. A repeated non-idempotent direct API request is a new attempt. |
| Process runs | accepted process submission transaction | Each new process ID counts once, including cancellation/failure after acceptance. Existing idempotency rules apply. |

Mission-generated jobs, processes and automation reservations use the same
meters. These independent units can all apply to the same workflow. No extra
charges for missions, trigger dispatch, schedules, integration operations or
tokens; their existing quotas are unchanged. Pricing does not bypass quotas.
Missing cycle blocks new metered admission; queued valid jobs wait if the
current cycle has not been opened, while revoked jobs still follow existing
worker failure behavior. Non-metered reads and review actions are unaffected.

## Statements and model economics

The commercial amount is base fee plus the sum of
`max(usage - included, 0) × overage_brl_cents`. There is no floating-point
currency arithmetic. All quantities and tariff values are bounded. Cycle dates
are UTC. Job cost belongs to the month the job started, even if it finishes
after month end. Finalize a past month only after any pending job costs have
settled (or the job worker recovers interrupted attempts as unknown).

```bash
python -m crewai_starter.ops billing-report --tenant demo_a --period 2027-01
python -m crewai_starter.ops billing-close --tenant demo_a --period 2027-01
```

Closing freezes the JSON statement, idempotently; no adjustments, credits,
proration or reopening are implemented. The CLI outputs JSON for operator
review/export, not an enforceable financial or fiscal document. A tenant admin
or auditor with `saas_usage` can use `GET /v1/billing/periods` and
`POST /v1/billing/statement` with only the period; tenant identity is derived
from authorization. The portal **Cobrança** view displays base fee, allowance,
overages and total. Operator-only report additionally contains internal
model-cost estimates; customer statements exclude that internal breakdown.
No cross-tenant financial control API or mutable pricing endpoint.

The integer observed LLMOps cost is recorded on finish in the same job
transaction, or unknown after interrupted recovery. A missing estimate is
never classified as zero. With an operator-selected fixed FX assumption,
known USD micro-costs convert conservatively to BRL cents. Revenue less model
cost is shown only if all started job costs are complete and FX is configured;
it excludes infrastructure, payroll, storage, partner costs, taxes and fees,
so is not profit or an actual provider bill. Legacy float cost estimates are
not considered authoritative for this calculation.

Billing tables are stored in the existing durable jobs database and included
in its offline backup. The ledger is bounded; at capacity, metered operations
fail closed. Do not delete billing rows or restore stale snapshots without
financial reconciliation. The application does not implement a general
accounting ledger, immutable external audit storage, or payment settlement.
