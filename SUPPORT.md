# Support & Troubleshooting Guide

> **Template Notice:** Replace the `[PLACEHOLDER]` fields below with your organization's real support details before going live.

---

## Contact Information

- **Support Email:** `[SUPPORT_EMAIL]` (e.g., `support@yourcompany.com`)
- **Help Portal / Issue Tracker:** `[SUPPORT_URL]` (e.g., `https://github.com/your-org/enterprise-ai-employee/issues`)
- **Support Hours:** `[SUPPORT_HOURS]` (e.g., `Monday–Friday, 09:00–17:00 UTC`)
- **Security Vulnerabilities:** Send responsibly to your configured `SECURITY_CONTACT` (never post secrets or vulnerabilities publicly).

---

## Before Contacting Support

1. **Check server health:** Open `GET /health` (process status) and `GET /health/ready` (database and vector store connectivity).
2. **Collect your Request ID:** Every API response includes an `X-Request-ID` header and every 500 error includes `Request ID: ...`. Share that Request ID so admins can trace the exact JSON log entry.
3. **Never share secrets:** Do **not** paste your `APP_API_KEY`, `GEMINI_API_KEY`, `.env` file contents, or raw bearer tokens into support tickets or screenshots.

---

## Common Issues

| Symptom | Likely Cause | Fix |
| --- | --- | --- |
| `401 Unauthorized` | Missing or invalid `APP_API_KEY` | Verify your Bearer token or ask an admin to issue a key via `python -m app.cli keys create`. |
| `429 Too Many Requests` (rate limit) | Exceeded per-minute `RATE_LIMIT_PER_MIN` | Wait for the `Retry-After` interval before retrying. |
| `429 Daily request limit exceeded` | Exhausted daily request quota | Check remaining quota via `GET /usage`; quota resets at `00:00 UTC`. |
| `503 Service Unavailable` on `/chat` | `GEMINI_API_KEY` missing or model unavailable | Set a valid `GEMINI_API_KEY` in `.env` and confirm `GEMINI_MODEL`. |
