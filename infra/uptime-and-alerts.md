# Uptime Monitoring and Alerts Guide

This guide explains how to monitor your **Enterprise AI Employee** server so you receive instant email or chat alerts if it ever goes down.

---

## 1. Which URLs to Monitor

Your app exposes two health URLs (both require **no API key** so external monitors can check them safely):

| Endpoint | Purpose | Healthy Response |
| --- | --- | --- |
| `GET /health` | **Liveness check** — confirms the web server is running and answering HTTP requests | `200 OK` (`{"status": "healthy", ...}`) |
| `GET /health/ready` | **Readiness check** — confirms both SQLite (`memory.db`) and the vector store (`vectors.sqlite3`) are reachable | `200 OK` (`{"status": "ready", "database": "ok", "vector_store": "ok"}`), or `503 Service Unavailable` |

> **Recommendation:** Point your uptime alert monitor at **`https://YOUR_DOMAIN/health/ready`** so you get alerted both when the app crashes *and* if the database/disk stops responding.

---

## 2. Connecting a Monitoring Service (Beginner Steps)

You can use any HTTP uptime monitor with a free tier — for example **UptimeRobot**, **Better Stack**, or **Pingdom**.

### Option A: UptimeRobot (Simple 3-Step Setup)
1. Sign up at UptimeRobot and click **Add New Monitor**.
2. Fill in:
   - **Monitor Type:** `HTTP(s)` (or Keyword)
   - **Friendly Name:** `Enterprise AI Employee Production`
   - **URL (or IP):** `https://YOUR_DOMAIN/health/ready`
   - **Monitoring Interval:** `5 minutes` (or `1 minute` on paid plans)
   - *(Optional Keyword Check)* Choose **"Keyword exists"**: `ready`
3. Under **Select Alert Contacts**, check your **email address** (and Slack/Discord webhook if desired) and click **Create Monitor**.

### Option B: Better Stack / Pingdom
1. Create a new **HTTPS Check** pointing to `https://YOUR_DOMAIN/health/ready`.
2. Set the expected HTTP status code to `200` and request timeout to `10 seconds`.
3. Add your team's email / on-call escalation contact to receive alerts after **2 consecutive failures** (avoids false alarms during a quick container restart).

---

## 3. Reading Logs and Admin Metrics

- **Structured JSON Logs:** Every request logs one JSON object per line to stdout with `timestamp`, `level`, `request_id`, masked `key_id`, `method`, `route`, `status`, and `duration_ms`. Secret keys and chat contents are never logged.
- **Prometheus Metrics (`GET /metrics`):** Requires an **admin API key** (`Authorization: Bearer <ADMIN_KEY>`). Returns Prometheus counters and gauges (`app_http_requests_total`, `app_http_errors_total`, `app_http_request_duration_seconds_sum`, `app_http_request_duration_seconds_count`, `app_active_sessions`) ready to scrape into Grafana / Prometheus.
