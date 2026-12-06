# Changelog

All notable changes to **Enterprise AI Employee** are documented in this file.
This project reads its canonical version string from `[project].version` in [`pyproject.toml`](pyproject.toml).

## [0.5.0] - 2026-12-06

### Added
- **Single-source versioning:** Version now reads from `pyproject.toml`, is exposed on `GET /health` and `GET /`, and appears in the dashboard footer.
- **CLI API key management (`python -m app.cli keys`):** Create, list, and revoke SQLite-backed API keys storing only SHA-256 hashes (never raw keys in DB or logs).
- **Daily request budgets & usage views:** Added `DEFAULT_DAILY_REQUESTS` setting, per-key daily overrides, HTTP `429` quota enforcement, `GET /usage`, `GET /usage/all` (admin), and a live **Requests Today** counter in the Home **Usage today** card.
- **Observability & alerts:** Switched runtime logs to single-line structured JSON with secret redaction, added `GET /health/ready` (SQLite + vector store readiness check), added admin-only `GET /metrics` in Prometheus exposition format, and documented alerting setup in [`infra/uptime-and-alerts.md`](infra/uptime-and-alerts.md).
- **Privacy & backup verification:** Added configurable `CHAT_RETENTION_DAYS` auto-purge (90 days default), admin caller-scoped JSON export and full wipe endpoints, [`docs/PRIVACY.md`](docs/PRIVACY.md), and [`scripts/restore_db.py`](scripts/restore_db.py) with round-trip restore verification.
- **Self-hosted frontend assets & strict CSP:** Bundled vendor libraries, OFL licenses, and WOFF2 fonts locally in `app/static/vendor/` with a strict `'self'` Content-Security-Policy header.

### Security & Operations
- Enabled Nginx `limit_req` rate limiting, `5MB` upload body sizing matching `MAX_UPLOAD_BYTES`, security headers, one-switch HTTPS template, beginner TLS guide in [`infra/DEPLOY.md`](infra/DEPLOY.md), and `nginx -t` CI validation.
- Removed conditional model/admin oracle disclosure from public `GET /health` and moved caller metadata to authenticated `GET /auth/status`.
- Added go-live checklist ([`README.md`](README.md#go-live-checklist)) and [`SUPPORT.md`](SUPPORT.md).
