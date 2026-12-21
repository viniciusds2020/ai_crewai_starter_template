# V4.4 — Corporate identity, SSO and controlled onboarding

Optional first-party OIDC Authorization Code flow with S256 PKCE, confidential
client authentication (client_secret_basic), exact issuer/audience/subject/nonce
verification, pinned RS256 public signing keys, and revocable opaque browser
sessions. CrewAI workflows, policy-based roles, quotas and worker service
credentials stay unchanged. No passwords, provider access tokens, refresh
tokens, or identity tokens are stored by Data-Flow.

## Configure

1. Provision the tenant, plan, named principal, roles and distinct internal
   key through the existing operator-owned governance policy. Use least
   privilege: tenant_admin manages access and reads usage; it does not grant
   job, automation, or integration permissions on its own. Keep all internal
   API keys private. Existing API/MCP/worker credentials still work.
2. Register a **confidential OIDC application** in a real identity provider
   (e.g. Keycloak; other providers require compatibility validation). Enable
   Authorization Code, S256 PKCE, RS256 ID tokens and client_secret_basic.
   Register exactly `https://ai.example.com/v1/identity/callback`, replacing
   the domain with the real portal. Require MFA and user lifecycle controls at
   the provider where appropriate. Only `openid` is requested.
3. Copy [identity.example.json](../examples/identity/identity.example.json)
   to the private governance directory. It is deliberately invalid until
   placeholders are replaced. Fill the exact issuer, HTTPS endpoints, portal
   origin (no trailing slash), client ID, and provider RSA JWKS public key
   values (`kid`, `n`, `e`, `kty`). Verify the provider key through a
   trusted operator channel; never copy a private key. There is no remote
   discovery or automatic key rotation. Pin up to eight current keys and
   schedule rotation before provider retirement.
4. Map each verified immutable OIDC subject (`sub` for this app/issuer) to
   exactly one existing governance tenant/principal. Do not use email,
   display names, external group claims, or arbitrary self-registration.
   A successful identity-provider login without a mapping is denied.
5. Put the confidential OIDC client secret in the deployment secret
   environment, not JSON, version control, logs or browser. Enable:
   
   ```dotenv
   STARTER_GOVERNANCE_MODE=enforced
   STARTER_SAAS_MODE=on
   STARTER_PORTAL=on
   STARTER_IDENTITY=on
   STARTER_IDENTITY_CONFIG=/app/governance/identity.json
   STARTER_IDENTITY_DB=/app/state/identity.sqlite3
   STARTER_OIDC_CLIENT_SECRET=...
   ```
   
   Identity is off by default. State is SQLite in a private operator-owned
   0700 directory; the file is restricted to 0600 and distinct from all
   durable application databases. Run `python -m crewai_starter.ops identity-validate`,
   then normal initialization and readiness checks.
6. Serve HTTPS from the configured exact origin; use the existing proxy
   rate limiter, do not add permissive CORS. Disable access logs containing
   callback URLs (authorization code/state) or request headers at every
   proxy and API. Docker now runs Uvicorn with `--no-access-log`; include this
   option when running Uvicorn manually. Verify TLS and provisioning
   with a real provider before production use.

## Onboard and offboard

After the initial JSON configuration, stop API and workers (configuration
maintenance window), provision the new tenant/principal/secret in governance
and obtain the verified immutable provider subject using its admin console.
With the private JSON file writable by the operator (0600), run locally:
   
```bash
python -m crewai_starter.ops identity-onboard --offline-confirmed \
  --tenant demo_b --principal billing_reader --subject VERIFIED_SUB
python -m crewai_starter.ops identity-validate
```

This adds one mapping atomically without editing tenant policy or granting
roles. Duplicate subject or principal, missing/inactive tenant, invalid
configuration and unsafe file permissions fail closed. In Docker the
governance mount is read-only; edit at the operator host, not the container.
Configuration changes invalidate existing browser sessions; edits to the
governance policy also invalidate revision-scoped durable records according
to the existing platform semantics. Plan migrations accordingly.

Tenant administrators can open **Usuários e acessos** to see only members
of their own tenant, roles, SSO enrollment and active session counts. They
may revoke a member's browser sessions, not change their roles, binding or
service key. Revocation terminates existing browser sessions; to permanently
block further SSO logins remove the mapping or disable the identity at the
provider and rotate internal service credentials as appropriate. Existing
API keys are unaffected by browser logout. Login, logout and revocation are
audited without credentials; in-flight authorized requests may finish.
Operator onboarding is not public self-service.

## Browser and operational boundary

- Secure, HttpOnly, SameSite=Lax host-only cookies; random session identifiers
  stored as SHA-256 hashes, TTL no longer than the ID token expiry and configured
  session lifetime (2–60 minutes). State is single-use, browser-bound and
  expires after five minutes. Token exchange uses no redirects and bounded
  response; pinned key and issuer checks reject unsigned or untrusted tokens.
- Session APIs require a custom header; mutations additionally require exact
  Origin; cross-site requests are rejected. No permissive CORS. The browser
  never receives the internal principal key in SSO mode.
- Policy or identity configuration revision changes invalidate sessions. The
  platform checks principal capabilities, tenant plan and governance on every
  request as for the API-key path.
- Provider-side global logout and continuous provider revocation are not
  implemented: Data-Flow logout revokes its local session; a still-active IdP
  session may subsequently authenticate again. Provider user disable plus
  mapping removal is appropriate for offboarding.
- Identity state is deliberately excluded from durable application backups.
  After restore, run `python -m crewai_starter.ops identity-purge --offline-confirmed`
  before serving traffic so old local sessions cannot survive a restore.
  Never restore a copied identity DB. Readiness checks verify config and
  private state. Use one host with the existing SQLite deployment model.
- No custom password system, self-service sign-up, SCIM, dynamic discovery,
  automatic JWKS refresh, billing or delegated role editing. Live provider
  interoperability and browser checks are required in a deployment pilot.
