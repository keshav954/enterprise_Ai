# Enterprise AI Employee: Multidomain Agentic AI Platform

[![CI Pipeline](https://github.com/keshav954/enterprise_Ai/actions/workflows/ci.yml/badge.svg)](https://github.com/keshav954/enterprise_Ai/actions/workflows/ci.yml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165+-009688.svg?logo=fastapi)](https://fastapi.tiangolo.com)
[![Python 3.13](https://img.shields.io/badge/Python-3.13+-3776AB.svg?logo=python)](https://python.org)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED.svg?logo=docker)](https://docker.com)
[![License: MIT](https://img.shields.io/badge/License-MIT-emerald.svg)](LICENSE)

A production-ready, multidomain agentic AI platform that serves as a general-purpose **AI Employee**. Equipped with **RAG semantic intelligence**, **persistent SQLite memory**, **deterministic data analytics**, and a **human-in-the-loop workflow engine**, it executes knowledge work reliably across business, education, HR, and software engineering domains.

👉 **[Customer User Guide](USER_GUIDE.md)** • **[Production Deployment](infra/DEPLOY.md)**

---

## 🌟 Core Architecture & Capabilities

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                       ENTERPRISE WEB DASHBOARD                              │
│     Universal Chat  •  Knowledge Base RAG  •  Workflows  •  Reports & Data   │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────────────┐
│                        AGENTIC ORCHESTRATION LAYER                          │
│        Plan → Execute → Verify Agentic Pattern with Human Approval Gates    │
└──────┬───────────────────────┬───────────────────────┬──────────────────────┘
       │                       │                       │
┌──────▼──────┐         ┌──────▼──────┐         ┌──────▼──────┐        ┌──────▼──────┐
│  KNOWLEDGE  │         │  AI DATA    │         │  WORKFLOW   │        │  WORKSPACE  │
│  BASE (RAG) │         │  ANALYST    │         │  ENGINE     │        │  & CODE     │
│ • SQLite Vec│         │ • Pandas    │         │ • Approval  │        │ • Files CRUD│
│ • MiniLM-L6 │         │ • NumPy     │         │ • Safe Test │        │ • Regex/Tree│
│ • PDF/DOCX/ │         │ • Plotly    │         │   Runner    │        │ • AST/Read  │
│   CSV/MD/TXT│         │ • HTML/MD   │         │ • Pytest TB │        │ • Sandbox   │
└─────────────┘         └─────────────┘         └─────────────┘        └─────────────┘
```

### 1. Universal Document Intelligence (RAG)
- **Multi-Format Ingestion:** Ingests `.md`, `.txt`, `.pdf` (page-by-page via `pypdf`), `.docx` (via `python-docx`), and `.csv` (tabular data).
- **Grounded Semantic Retrieval:** Embeds chunks via `SentenceTransformers (all-MiniLM-L6-v2)` and indexes into a persistent **SQLite + NumPy** vector store.
- **Audit-Ready Citations:** Every retrieved fact returns explicit source references, page numbers, and similarity confidence scores. Hallucination guardrail states *"not documented"* when evidence is lacking.
- **Document Comparison:** Built-in `compare_documents` tool detects discrepancies and overlaps between policies.

### 2. AI Data Analyst (Deterministic Computation)
- **Zero Hallucination Arithmetic:** Strict segregation between reasoning and calculation. All sums, averages, medians, and aggregations are computed deterministically via **Pandas** and **NumPy**—never LLM mental arithmetic.
- **Automated Profiling:** Generates column health, missing value counts, unique distributions, and statistical summaries for CSV and Excel files.
- **Interactive Visualizations:** Renders standalone interactive charts using **Plotly** (HTML/JS) saved to `reports/charts/`.
- **Executive Reports:** Generates decision-ready Markdown reports saved to `reports/`.

### 3. Agentic Workflow Engine & Human Approval Gates
- **Plan → Execute → Verify:** Decomposes complex user goals into tracked steps with explicit status tracking (`pending`, `in_progress`, `awaiting_approval`, `verified`, `rejected`).
- **Human-in-the-Loop Safeguards:** Consequential actions (file overwrites, database mutations, purchase orders) trigger approval pauses until explicitly granted by a human reviewer.
- **Developer Execution Tools:** Restricted subprocess test runner (`run_project_tests`) and intelligent failure diagnosis (`summarize_test_failures`).

### 4. Enterprise Security & Multi-Tenant Hardening
- **API Key Authentication (`APP_API_KEY`):** Constant-time comparison (`secrets.compare_digest`) supporting comma-separated authorized keys. Required header: `Authorization: Bearer <key>` on all routes except `GET /health` and static files. Production startup validation enforces strong keys (min 24 chars, non-placeholder, non-empty); development mode defaults to isolated `"dev_default"`.
- **Per-User Workspace Isolation:** Each API key operates inside an isolated sandbox directory (`workspace/<key_hash[:16]>/`). Callers cannot inspect, read, overwrite, search, or delete another user's files. Path traversal (`..`), absolute paths, and sandbox root modifications (`.` / delete / rename) are blocked.
- **Admin Access Control (`APP_ADMIN_KEYS`):** Privileged operations are restricted to keys specified in `APP_ADMIN_KEYS` (or the primary `APP_API_KEY` if none explicitly set). Non-admin keys receive `403 Forbidden` on knowledge base uploads (`POST /knowledge-base/upload`), index rebuilds (`POST /knowledge-base/rebuild`), test runs (`POST /workflows/run-tests`), and corresponding agent tools (`rebuild_knowledge_base`, `run_project_tests`).
- **Conflict Prevention on Uploads:** Uploading duplicate files requires an explicit `?overwrite=true` query parameter, otherwise returning `409 Conflict`.
- **Caller Session Isolation:** Every chat session is scoped to the sha256 hash of the caller's API key in SQLite and memory. `/sessions` lists only the caller's sessions; cross-session read or deletion attempts return `404 Not Found`.
- **Tiered Rate Limiting:** Sliding-window rate limiters per API key returning HTTP `429 Too Many Requests` with dynamic `Retry-After` header:
  - Standard routes (`RATE_LIMIT_PER_MIN`, default 30): chat, analytics profiling, task workflows.
  - Resource-intensive routes (`RATE_LIMIT_HEAVY_PER_MIN`, default 5): document uploads, vector rebuilds, project test runs.
- **Restricted Test Subprocess:** `run_project_tests` strictly accepts relative paths resolving inside `<project>/tests/`, rejecting CLI flag injection (`-*`), absolute paths, and traversal segments. Output is capped at 8,000 characters with a strict 60-second execution timeout.
- **CORS Hardening (`ALLOWED_ORIGINS`):** Origins configured via comma-separated list. Wildcard `*` is strictly forbidden from combining with `allow_credentials=True`.
- **XSS Protection & Vendored Static Assets:** Web dashboard bundles both `DOMPurify` and `marked` locally in `app/static/vendor/` for offline XSS sanitization and strict escaping.
- **Request-ID Tracing & Safe Structured Logging:** Middleware assigns a unique `X-Request-ID` to every request. Unhandled exceptions are logged with full stack traces on the server while returning generic sanitized messages (`Internal Server Error. Request ID: ...`) to clients. Sensitive keys and message bodies are never logged.
- **Vulnerability Disclosure (`SECURITY_CONTACT`):** Set `SECURITY_CONTACT` (e.g., `mailto:security@yourcompany.com`) to serve RFC 9116 `/.well-known/security.txt`. When unset, the endpoint returns `404 Not Found`.

### Security Model
| Layer | Defense Mechanism | Scope |
|---|---|---|
| **Identity & Auth** | Constant-time bearer token check, production key strength audit | All protected endpoints |
| **Authorization** | Role-based RBAC (`APP_ADMIN_KEYS`) | KB mutations, test executions |
| **Workspace Sandboxing** | ContextVar-scoped folder isolation (`workspace/<hash[:16]>/`) | All file, code, and search tools |
| **Abuse Mitigation** | Dual-tier sliding window rate limits (`RATE_LIMIT_PER_MIN`, `RATE_LIMIT_HEAVY_PER_MIN`) | Per API key hash |
| **Execution Sandbox** | Whitelisted pytest paths inside `tests/`, flag denial, 60s timeout | Developer test runner |
| **Web & Client** | Vendored DOMPurify HTML sanitization, strict fail-closed escaping, CORS lockdown | Browser dashboard |

### 5. Reliability, Startup Performance & Tool Safety
- **Lazy Initialization:** App starts in milliseconds even without a `GEMINI_API_KEY` configured. `GET /health` reports `gemini_configured=false`; `/chat` returns HTTP 503 Service Unavailable with a clear resolution message.
- **Fast Startup (Lazy Embedding & PyTorch):** `sentence_transformers` imports are lazy-loaded on first vector query, reducing `app.main` import time from >14s to <1s.
- **Single-Worker ASGI Concurrency:** Server runs with a single Uvicorn worker (`--workers 1`). Single-process execution prevents SQLite write lock contention, while in-memory session handles and rate limits are synchronized using threading locks.
- **Persistent SQLite with WAL Mode:** `MEMORY_DB_PATH` defaults to `data/memory.db` (persistent Docker volume). Configured with `PRAGMA journal_mode=WAL` and `PRAGMA busy_timeout=5000` with automatic one-time migration from legacy paths.
- **Tool Safety Caps & Traversal Guards:** File reads/writes capped at 1 MB. Tool output returned to the LLM truncated to 20,000 characters. All workspace, search, and code tools strictly reject absolute paths, traversal (`..`), and symlink escapes.
- **Offline Test Double (`GEMINI_FAKE=1`):** Scriptable test double for zero-latency, quota-free CI and integration testing. Strictly forbidden in production (`ENV=production` refuses to start if `GEMINI_FAKE=1`).
- **Verified Model Default & Fallback (`GEMINI_MODEL`, `GEMINI_FALLBACK_MODELS`):** Configured centrally in `app/config/settings.py` (default `gemini-3.8-flash`, fallback `gemini-3.5-flash-lite`). Startup checks the Gemini API's model list and logs a warning if the configured model is missing; `/health` omits the model name for unauthenticated callers.

---

## 🛠️ Complete 39-Tool Registry

| Suite | Count | Tools |
|---|---|---|
| **Company & Core** | 1 | `get_company_info` |
| **Workspace File CRUD** | 10 | `list_workspace_files`, `read_workspace_file`, `write_workspace_file`, `append_workspace_file`, `delete_workspace_file`, `create_workspace_folder`, `delete_workspace_folder`, `rename_workspace_item`, `move_workspace_item`, `copy_workspace_item` |
| **Workspace Inspection** | 4 | `workspace_tree`, `workspace_summary`, `get_file_information`, `count_workspace_files` |
| **Search & Discovery** | 4 | `search_workspace_files`, `search_text_in_workspace`, `search_workspace_text`, `find_workspace_files` |
| **Code Intelligence** | 4 | `read_multiple_workspace_files`, `read_workspace_lines`, `replace_text_in_file`, `list_python_files` |
| **Knowledge Base (RAG)** | 3 | `search_knowledge_base`, `rebuild_knowledge_base`, `compare_documents` |
| **AI Data Analyst & ML** | 7 | `analyze_csv_file`, `analyze_excel_file`, `calculate_data_summary`, `create_data_chart`, `generate_analysis_report`, `predict_task_delay`, `get_ml_model_status` |
| **Workflow & Verification** | 6 | `create_task_plan`, `get_task_status`, `request_task_approval`, `verify_task_result`, `run_project_tests`, `summarize_test_failures` |

---

## 🚀 Quickstart & Setup

### Prerequisites
- Python 3.11+ (Python 3.13 recommended)
- Google Gemini API Key ([Google AI Studio](https://aistudio.google.com/))

### 1. Local Installation

```bash
# Clone the repository
git clone https://github.com/keshav954/enterprise_Ai.git
cd enterprise_Ai

# One-click setup & launch:
# Windows: start.bat
# macOS / Linux: chmod +x start.sh && ./start.sh

# Or manual virtual environment setup:
python -m venv .venv
# Linux/macOS: source .venv/bin/activate | Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Configure environment variables
cp .env.example .env
# Open .env and set GEMINI_API_KEY=your_key_here
# Optional: set SEED_SAMPLE_DATA=1 to copy demo docs & CSVs from samples/ on startup
```

### 2. Run the Application

```bash
# Launch unified CLI entrypoint
python run.py

# Or with auto-reload for local development:
python run.py --reload --port 8000
# Or train the ML delay model directly on the real Kaggle DataCo dataset (~180k orders):
python scripts/import_kaggle_dataset.py --train
```

Open your browser to:
- **Web Dashboard:** `http://localhost:8000/` or `http://localhost:8000/dashboard`
- **Interactive OpenAPI Docs:** `http://localhost:8000/docs`
- **Health Diagnostics:** `http://localhost:8000/health`

---

## 📡 REST API Reference

### Universal Chat
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/auth/status` | Validate caller API key and return `model`, `is_admin`, and runtime `env` |
| `POST` | `/chat` | Send prompt to AI Employee (`message`, optional `session_id`) |
| `GET` | `/chat/{session_id}/history` | Retrieve full message thread for session |
| `DELETE` | `/chat/{session_id}` | Clear and reset a chat session |
| `GET` | `/sessions` | List all active and stored session IDs |
| `GET` | `/tools` | List all 39 registered tools and schema descriptions |

### Knowledge Base & RAG Management
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/knowledge-base/stats` | Document, chunk, and embedding model statistics |
| `GET` | `/knowledge-base/documents` | List stored files with size and modification date |
| `POST` | `/knowledge-base/upload` | **[Admin Only]** Upload `.md`, `.txt`, `.pdf`, `.docx`, or `.csv` (requires `?overwrite=true` for duplicates) |
| `POST` | `/knowledge-base/rebuild` | **[Admin Only]** Force semantic vector store rebuild |

### Analytics & Data Intelligence
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/analytics/datasets` | List `.csv`, `.xlsx` datasets in workspace |
| `POST` | `/analytics/analyze` | Exploratory data profiling on dataset |
| `POST` | `/analytics/calculate` | Deterministic Pandas group-by calculation |
| `GET` | `/analytics/reports` | List generated reports and Plotly charts |
| `GET` | `/analytics/reports/{file}` | Download or view Markdown executive report |
| `GET` | `/analytics/charts/{file}` | Serve interactive Plotly HTML chart |
| `GET` | `/analytics/model-info` | Return trained ML task-delay model status and metrics |
| `POST` | `/analytics/train` | **[Admin Only]** Train or retrain the task-delay scikit-learn model |
| `POST` | `/analytics/predict-delay` | Predict expected task delay (days) and schedule risk tier |

### Workflows & Agentic Orchestration
| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/workflows/plan` | Decompose goal into steps with approval gates |
| `GET` | `/workflows/tasks` | List all active workflows and statuses |
| `GET` | `/workflows/tasks/{id}` | Live workflow execution logs and step breakdown |
| `POST` | `/workflows/tasks/{id}/approval-request` | Pause workflow step and request human review |
| `POST` | `/workflows/tasks/{id}/approve` | Submit human approval decision (`approved: true/false`) |
| `POST` | `/workflows/tasks/{id}/verify` | Verify task deliverables against criteria |
| `POST` | `/workflows/run-tests` | **[Admin Only]** Run pytest test runner in restricted subprocess |
| `POST` | `/workflows/diagnose-failures` | Analyze pytest failure stack traces |

---

## 🐳 Production Deployment

### 1. Single-Server AWS EC2 Production Guide
For full setup on AWS EC2 Ubuntu Linux with Docker Compose, Nginx reverse proxy, Certbot SSL, and automated backups, see:
👉 [Production Deployment Guide (infra/DEPLOY.md)](infra/DEPLOY.md) and [Nginx Configuration (infra/nginx.conf)](infra/nginx.conf).

### 2. Docker Compose (Quickstart)

First copy `.env.example` to `.env`, set a strong 32+ char `APP_API_KEY`, and on Linux hosts ensure writable bind-mount permissions for container UID `10001`:

```bash
cp .env.example .env
mkdir -p data workspace knowledge_base reports
# On Linux hosts:
sudo chown -R 10001:10001 data workspace knowledge_base reports

docker compose up --build -d
```
Docker Compose configures volume mounts for `workspace/`, `data/`, `knowledge_base/`, and `reports/` to preserve data across container restarts.

> [!NOTE]
> The Dockerfile sets `ENV=production` by default. In production mode, strong API keys (minimum 24 characters, non-placeholder) are strictly required, and offline test doubles (`GEMINI_FAKE=1`) are refused. When running smoke tests or local containers with test keys/fake LLMs, explicitly pass `-e ENV=development` (e.g. `docker run -e ENV=development ...`).

### 3. Container Smoke Test

```bash
python scripts/smoke_test.py --base-url http://localhost:8000 --api-key your_secret_api_key_here
```

### 4. Cloud Deployment (Render / Railway / Heroku)
- **Render:** Connect the repo. Render reads [`render.yaml`](render.yaml) automatically with starter plan, health check, and persistent disk.
- **Railway / Heroku:** Deploys via [`Procfile`](Procfile) with Gunicorn and single Uvicorn worker (`--workers 1`).

---

## 🧪 Testing & Verification

The project includes **175+ automated tests** with **80%+ statement coverage**, including unit tests, security hardening checks, concurrency load tests, Playwright browser end-to-end tests, and container smoke tests:

```bash
# Run the complete test suite
pytest -v

# Run with coverage report
pytest --cov=app --cov-report=term-missing --cov-fail-under=80 -m "not slow"

# Code style and lint check
ruff check .

# Run container smoke test against running instance
python scripts/smoke_test.py --base-url http://localhost:8000 --api-key <key>
```

---

## 📦 Updating dependencies

Minor and patch updates are grouped into a single weekly Dependabot PR (no auto-merge); major version upgrades are ignored by Dependabot and must be tested in a manual PR. Whenever `requirements.txt` changes, regenerate `requirements.lock` and re-verify:

```bash
# 1. Regenerate universal lockfile (preserving CPU-only PyTorch)
uv pip compile requirements.txt --universal --python-version 3.13 --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match -o requirements.lock

# 2. Install exact locked packages locally
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.lock
pip check

# 3. Run security audit, linter, and tests
python scripts/check_pip_audit.py
ruff check .
GEMINI_FAKE=1 ENV=development pytest -m "not slow" --cov=app --cov-fail-under=80
```

---

## 🚀 Go-live checklist

Review and complete every item below before exposing the server to real users:

- [ ] **Production mode:** Set `ENV=production` and `GEMINI_FAKE=0` in `.env`.
- [ ] **Strong API keys:** Generate a random 32+ character `APP_API_KEY` (and optional `APP_ADMIN_KEYS` or CLI-issued keys via `python -m app.cli keys create`). Never leave placeholder keys.
- [ ] **Gemini API key & model check:** Set a valid `GEMINI_API_KEY` and manually verify your `GEMINI_MODEL` name works cleanly in your environment.
- [ ] **Security contact:** Set `SECURITY_CONTACT=mailto:security@your-domain.com` so `/.well-known/security.txt` is published cleanly.
- [ ] **Exact domain in CORS:** Replace localhost defaults in `ALLOWED_ORIGINS` with your exact `https://your-domain.com` origin (never use `*` with credentials).
- [ ] **HTTPS enabled:** Switch on the HTTPS server block in [`infra/nginx.conf`](infra/nginx.conf) with your real domain and Certbot SSL certificates (see [`infra/DEPLOY.md`](infra/DEPLOY.md#turn-on-https)).
- [ ] **Backup & restore verified:** Run a backup (`scripts/backup_db.py`) and confirm a dry-run/test restore (`scripts/restore_db.py --dry-run`) succeeds on your target server.
- [ ] **Uptime monitoring & legal pages:** Connect UptimeRobot / Better Stack to `/health/ready` ([`infra/uptime-and-alerts.md`](infra/uptime-and-alerts.md)), and fill in placeholders in [`docs/PRIVACY.md`](docs/PRIVACY.md) and [`SUPPORT.md`](SUPPORT.md).

---

## 📄 License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
