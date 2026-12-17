# Security architecture

| Control | Implementation | Evidence |
|---|---|---|
| Password storage | argon2id (`argon2-cffi`), ≥10 chars mixing 3 character classes; dummy hash check equalises login timing for unknown e-mails | `platform/security.py` |
| Brute force | 5 failed logins → 15-minute lockout; per-IP rate limit 20 auth requests/min, 300 API requests/min (Redis, fails open) | `identity/service.py`, `platform/observability.py` |
| Tokens | HS256 JWT access tokens (15 min, `sid` bound to a server-side session); opaque refresh tokens stored only as SHA-256, rotated on every use; re-use of a rotated token revokes the whole session family; logout/password reset revoke sessions | `test_identity.py`, `test_tenant_isolation.py::test_invalid_and_forged_tokens` |
| Single-use links | E-mail verification, password reset and invitations: random tokens stored hashed, expiring, single-use; e-mail bodies containing them are redacted after delivery | `test_events.py::test_notification_survives_smtp_outage` |
| Machine credentials | Integration API keys (`rdk_…`), shown once, stored hashed, scoped (`tracking:ingest`, `simulation:read`), revocable, expiring | `identity/service.py` |
| Authorization | Role → permission mapping per organisation type (`platform/rbac.py`), checked server-side in every service function; frontend menus are cosmetic | `test_tenant_isolation.py::test_role_permissions_are_enforced_server_side` |
| Tenant isolation | Every query is scoped to the active organisation or an explicit relationship (shipper/carrier of a shipment, provider of a job, driver of a trip). Other tenants' records return 404 | `test_tenant_isolation.py` (reads, writes, GPS for foreign vehicles, documents) |
| Location privacy | Tracking endpoints require `tracking:read` in the vehicle's organisation; recipients see only their shipment's position while it is on the road, never driver/vehicle/price | `test_dispatch.py` (public tracking assertions) |
| Input validation | Pydantic models with bounds; GPS: coordinates, timestamp window (≤2 min future, ≤7 days old), speed, vehicle ownership, trip match; DB errors mapped to 409/422, never 500 | `test_tracking.py` |
| File uploads | 10 MB limit, magic-byte sniffing (not client Content-Type), allow-list PDF/JPEG/PNG/WEBP, server-generated tenant-prefixed keys, presigned 5-minute download URLs | `test_tenant_isolation.py::test_invalid_upload_rejected` |
| Idempotency | Bookings, shipment creation and payments accept `Idempotency-Key`; the key is stored in the business transaction so concurrent duplicates replay the first result | `test_freight_marketplace.py`, `test_billing.py` |
| Audit | Every mutation writes `audit_logs` (actor, org, action, entity, changes, IP, user agent, correlation id); visible to org admins (own tenant) and platform admins | `/api/v1/audit-logs` |
| Secrets | No secrets in the repo (`.env.example` only, `.demo-keys.json` git-ignored); production refuses the default JWT secret; on AWS secrets live in Secrets Manager and pods use IRSA | `config.py`, Terraform `modules/secrets`, `modules/iam` |
| Transport | TLS at the ALB (ACM); RDS `rds.force_ssl=1`; ElastiCache in-transit encryption; S3 bucket policy denies non-TLS | Terraform modules |
| Containers & K8s | Non-root (uid 10001), read-only root FS, all capabilities dropped, seccomp RuntimeDefault, NetworkPolicies (default-deny ingress; backends only from RoadOS pods/monitoring) | Helm templates |
| Supply chain | CI: ruff (incl. bandit rules), Trivy image scan (fixable CRITICAL fails), pip-audit, npm audit, gitleaks | `.github/workflows/ci.yml` |
| CI/CD credentials | GitHub OIDC → IAM role scoped to the repo/branch; no AWS keys in GitHub | Terraform `modules/iam` |

## Known gaps (honest)

* No PostgreSQL row-level security (isolation is application-level and tested).
* No MFA, no SSO/OIDC login for end users.
* Rate limiting is per IP and fails open if Redis is down.
* Refresh tokens are kept in `localStorage` by the SPA (XSS would expose them); an httpOnly-cookie flow is the
  recommended next step.
* Demo seed data uses a shared, documented password for `*.roados.demo` accounts — never seed a real environment.
