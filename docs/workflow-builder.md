# V4.6 — Visual Workflow Builder

The low-code editor is a first-party extension of the SaaS Portal and
the existing CrewAI process engine. No Node build, UI library, separate
execution runtime, external assets or arbitrary scripts are required.
Enable in an enforced SaaS environment:

```dotenv
STARTER_GOVERNANCE_MODE=enforced
STARTER_SAAS_MODE=on
STARTER_PORTAL=on
STARTER_WORKFLOW_BUILDER=on
```

Initialize and preflight with the normal operator CLI. Start the existing
process worker and job worker (for agent steps). Configure the usual state,
governance, model gateway and optionally SSO and billing. Open `/portal`,
authenticate as a principal with `automation`, and choose **Editor de fluxos**.

## Build and execute

1. Create a starter flow (linear approval or conditional triage), or open
   an existing definition. Enter a title. Select a node on the canvas and
   configure its properties in the inspector.
2. Use the palette to add automation, condition, human approval, CrewAI agent
   or end nodes. The first node must be an automation. Add up to twelve steps,
   use the up/down controls for execution order, and select forward targets.
   Each condition has explicit true/false paths and references a previous
   automation guaranteed to execute on every incoming path. There is no
   arbitrary code, external integration action, or free routing to URLs.
3. Validation checks the graph locally and revalidates the authoritative
   native process contracts on the server. It does not enqueue anything,
   invoke models or charge usage. Agent steps require the existing
   `generate` capability and model-processing policy. At most two per flow.
4. Save an immutable version. The first save creates a definition; editing
   the latest version creates a new revision (an identical retry is a no-op).
   Use the version selector to inspect or execute older versions. Save a copy
   to edit an old version without overwriting history. Concurrent editors
   receive an optimistic version conflict rather than losing a saved edit.
5. Execute only a saved version with explicit confirmation. The server
   compiles that exact version to the native `ProcessRequest` and admits it
   atomically using the existing process store. The worker executes
   deterministic rules, branch predicates, approval waits, and agent jobs.
   Use the execution history to open the normal process detail for status,
   approvals/cancellation and the existing jobs view for agent review.

Automation nodes can contain 1–100 typed records. Records and topics are
part of the immutable version. Runs repeat those saved inputs; **there are
no runtime parameters, secrets, file uploads or templated variables** yet.
Do not save sensitive material that your tenant has not authorized for
storage and processing. The existing agent topic screening applies at
validation, save and execution.

## API and persistence

All routes require the existing `automation` action and enforced, active
SaaS governance. API key and browser SSO paths keep their current semantics.
The request contracts reject unknown fields and node types.

| Method | Path | Body |
|---|---|---|
| GET | /v1/workflows | — |
| POST | /v1/workflows/validate | draft {title, steps} |
| POST | /v1/workflows | {event_id, draft} |
| POST | /v1/workflows/detail | {workflow_id, version?} |
| POST | /v1/workflows/update | {workflow_id, expected_version, draft} |
| POST | /v1/workflows/run | {workflow_id, version, event_id} |

See [synthetic triage example](../examples/workflows/triage.json). A run is
idempotent for the same definition version and event ID. Repeat that ID
after a lost response; before refreshing the browser, inspect execution
history to avoid inadvertently requesting a new run. The saved run index
protects retries even if an operator has removed an old process record.
A new run event creates a new process and can consume billing units.
A repeat click after confirmed success creates a new event when explicitly
authorized by the user.

Designs use the existing tenant/principal/policy-revision ownership scope,
not shared editing across users. A change in the governance policy revision
makes earlier designs unavailable through the client, as it does for
existing process records. Explicit operator migration is not included.
Data remains in the private jobs SQLite database and its offline backup;
designs, versions and run links are bounded (500 definitions overall,
30 per principal/revision, 20 versions each, 64 MiB aggregate serialized
design data, 5,000 run links). Do not delete rows or restore stale backups
without reconciling workflow and billing history.

## Validation and limitations

Server validation is authoritative; browser validation is convenience.
The diagram is a bounded vertical canvas with explicit connections and
keyboard-selectable nodes, not a free-form drag-and-drop editor.
It has no automatic workflow generation, marketplace deployment,
parallel/looping graph execution, new connector types, import/export files,
or live collaborative editing. Existing forward-only graph and permission
rules are deliberately retained. Browser edits are held in memory until
saved; switching or closing an unsaved editor prompts for confirmation
where the browser supports it. No model calls occur until an authorized
process actually reaches an agent step.

Run the Python tests plus dependency-free JavaScript graph tests:
```bash
python -m unittest discover -s tests -p test_v46.py -v
node --test tests/test_workflow_ui.cjs
```
A real browser visual and interaction check should be part of a deployment
pilot. The Node tests validate graph logic and SVG construction, not layout
or actual browser execution.
