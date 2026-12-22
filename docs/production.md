# V4.0 — Production Foundation

This release extends native CrewAI (including Jarvis, tenant plans, human approvals and durable automation) with private inference, readiness, worker liveness and offline recovery. It is a single-host production candidate, not a high-availability or compliance certification.

## 1. Private Ollama inference

Groq remains the default and OpenAI remains local-governance only. Select Ollama with a locally installed model:

    STARTER_LLM_PROVIDER=ollama
    OLLAMA_MODEL=qwen2.5:7b
    STARTER_OLLAMA_URL=http://127.0.0.1:11434

For Compose, use http://host.docker.internal:11434 or a private service named ollama. Install the model on the Ollama host and test structured output and actual prompt/completion token reporting before customer work. The model is an example, not a quality guarantee. The pinned CrewAI version routes ollama_chat/<model> through Ollama's OpenAI-compatible API. A changed model or endpoint invalidates already admitted jobs; endpoint identity is fingerprinted in the stored route. No per-request provider selection, automatic paid fallback, or model training is added. Existing embeddings configuration is independent.

Restrict Ollama to loopback, a private firewall network or VPN; never expose port 11434 to the Internet. Disable Ollama cloud features, prohibit cloud models and outbound forwarding on the model host, and configure NO_PROXY for the endpoint. The gateway rejects public addresses, credentials and URL paths, but cannot attest to server weights, DNS or forwarding. In enforced/SaaS mode the existing policy and metered job queue still apply. If token accounting is missing, existing quota gates may quarantine the result.

## 2. Prepare a VPS

Use a dedicated service account, encrypted disk where appropriate, restricted SSH, firewall, TLS reverse proxy and private volumes. A fresh Compose volume inherits the image state directory ownership and mode; for an existing volume stop all services and verify owner UID 10001 and mode 0700 before migration. Back up existing state first using an offline SQLite backup or storage snapshot; the V4 CLI requires the V4 schema to have been initialized. Never change a local/enforced database marker to SaaS; use fresh SaaS stores or a separately reviewed migration.

Copy .env.example to .env (mode 0600), supply unique random principal keys and provision a reviewed policy with a plan per tenant (see [SaaS](saas.md)). Example paths in the Compose state volume:

    STARTER_PRODUCTION_MODE=on
    STARTER_GOVERNANCE_MODE=enforced
    STARTER_SAAS_MODE=on
    STARTER_GOVERNANCE_POLICY=/app/governance/policy.yaml
    STARTER_GOVERNANCE_AUDIT=/app/state/audit.sqlite3
    STARTER_JOBS_DB=/app/state/jobs.sqlite3
    STARTER_TRIGGERS_DB=/app/state/triggers.sqlite3
    STARTER_OPS_DIR=/app/state/ops
    STARTER_REQUIRED_WORKERS=jobs,processes,triggers

Use the same settings, policy, manifests and knowledge snapshots on each app/worker container. Build and initialize while the stack is stopped:

    docker compose build
    docker compose run --rm --no-deps api mkdir -m 700 -p /app/state/ops /app/state/backups
    docker compose run --rm --no-deps api python -m crewai_starter.ops init
    docker compose --profile jobs --profile triggers --profile processes up -d
    docker compose exec api python -m crewai_starter.ops preflight
    curl --fail http://127.0.0.1:8000/ready

Native Linux deployments can use the same Python CLI under the service account, with absolute private state paths. Initialization is idempotent and does not reset existing records. Production mode refuses local governance.

The API remains loopback-published in Compose. Configure a TLS proxy to limit request size/rate, omit sensitive headers/query strings from logs and restrict operational endpoints to trusted monitoring. Example: [Nginx configuration](../deploy/nginx.conf.example) (replace domain, certificate and limits; validate before activation).

## 3. Operations

- GET /health: process liveness, compatible with existing clients.
- GET /ready: generic 200/503, no paths, credentials or tenant data. Checks configuration, private state, expected tables and trust mode markers, audit capacity and required worker heartbeats. Does not contact a model, check inference quality, or test all knowledge providers.
- python -m crewai_starter.ops preflight: same checks plus SQLite quick_check; fixed check names and booleans, exit 0 on success or 2 otherwise.
- Each worker writes a private atomic heartbeat every five seconds; stopped or older-than-30-second heartbeat fails readiness. This proves process liveness, not task progress. Monitor queue delays, failures, token usage, disk space, audit capacity, CPU/RAM/GPU and synthetic inference separately.
- Docker health remains process liveness. Configure external routing/monitoring to honor readiness; an unhealthy readiness check alone does not stop API requests.
- SIGTERM allows the current worker iteration to finish within the container stop grace period. Existing recovery handles interrupted work. Do not run multiple copies of a worker against the same SQLite files.

## 4. Backup and disaster recovery

Stop **all** writers, including API, workers, CLI/MCP and administration. Backup acquires the three worker locks but cannot detect a running API or other writers; the offline flag is an operator assertion.

    docker compose --profile jobs --profile triggers --profile processes stop
    docker compose run --rm --no-deps api python -m crewai_starter.ops backup --offline-confirmed --destination /app/state/backups/backup-001
    docker compose run --rm --no-deps api python -m crewai_starter.ops verify --directory /app/state/backups/backup-001
    docker compose --profile jobs --profile triggers --profile processes up -d

Each backup is a new private directory with SQLite snapshots and a SHA-256 manifest. Verification checks expected schemas, hashes and SQLite integrity; the manifest detects accidental corruption, not malicious replacement. Backups contain tenant data: encrypt, copy off-host, restrict permissions, retain according to contract and test restore.

Backup covers jobs/processes/Jarvis/tenant automation counters, triggers and governance audit only. Separately protect policy, keys (secret manager), knowledge, snapshots, retrieval indexes, memory/state and configuration. Stores remain subject to their capacity limits.

Restore into a **new** private state directory while offline: verify backup, copy the three DBs to configured destination paths with mode 0600, ensure policy and trust mode match the original deployment, initialize separate state, before starting workers on V4.1+ restored stores, follow the [integration quarantine procedure](integrations.md#durability-accounting-and-recovery) if integration requests exist. Start workers and run preflight. Preserve original state until validated. Never restore over a live writer. Define recovery point and recovery time targets; one VPS cannot guarantee failover. Multi-node deployment requires distributed transactional queue, shared state and coordination.

## 5. Acceptance checklist

- Run CI, validate container image and test the selected model.
- Exercise tenant mission and approval without cross-tenant leakage.
- Test worker death, restart, audit/queue capacity alerts and TLS.
- Test backup/restore on a disposable deployment and measure recovery time.
- Perform load and cost benchmarks before promising a customer SLA.

### Optional V4.9 incident scheduler

If incident management is enabled, stop the incident scan/delivery scheduler
along with the API and workers before an offline backup or restore. After
restore, run `python -m crewai_starter.ops incident-quarantine --offline-confirmed`
before re-enabling delivery; restored pending/sending notifications must not
be blindly replayed. See [incident management](incidents.md) for scheduler,
routing, capacity and recovery semantics.
