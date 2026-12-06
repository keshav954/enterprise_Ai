# Enterprise AI Employee — Customer User Guide

Welcome to the **Enterprise AI Employee** platform. This guide explains how to start, navigate, and leverage the platform for autonomous business, data, engineering, and operations workflows.

---

## 1. Quick Start (30 Seconds)

### Option A: One-Click Launch (Recommended)

- **Windows Users:** Double-click **`start.bat`**
- **macOS / Linux Users:** Run **`./start.sh`**

The launcher automatically:
1. Detects or creates a Python environment.
2. Checks your configuration (`.env`).
3. Starts the server and opens your browser to **http://127.0.0.1:8000** (or your configured `PORT`).

### Option B: Docker Production Launch

First create `.env`, set a strong 32+ char `APP_API_KEY`, and on Linux hosts ensure writable bind-mount ownership for container `UID 10001`:

```bash
cp .env.example .env
# Edit .env and set a strong APP_API_KEY (and GEMINI_API_KEY if ready)
mkdir -p data workspace knowledge_base reports
# On Linux hosts:
sudo chown -R 10001:10001 data workspace knowledge_base reports

docker compose up -d --build
```

Access the dashboard at **http://127.0.0.1:8000** (or **http://localhost:8000**).

---

## 2. Platform Navigation (The 4 Workspace Screens)

The platform is organized into 4 dedicated screens accessible from the top navigation bar:

```
[ Enterprise AI ]   [ Home ]   [ Assistant ]   [ Approvals (0) ]   [ Library ]
```

### Screen 1: Home Dashboard
- **Goal Bar:** Enter any business goal or question, or click quick-start chips (for example *Analyze monthly_sales.csv* or *Summarize handbook policies*, which use demo files when `SEED_SAMPLE_DATA=1` or your own uploaded equivalent files).
- **Knowledge Base Bento:** Displays active document counts, semantic chunk counts, and vector index synchronization status.
- **Approvals Tile:** Shows pending workflow human-approval gates requiring authorization.
- **Usage Metrics:** Displays the active foundation model (`gemini-3.8-flash`), registered tools (37 total), and server status.
- **Recent Activity:** Instant 1-click access to resume previous task sessions.

### Screen 2: Autonomous Assistant
- **Task Header:** Displays your current goal and unique session ID.
- **Dynamic Plan Card:** Displays the AI's internal **Plan → Execute → Verify** multi-step workflow with real-time state indicators.
- **Synthesized Result Card:** Formatted markdown output with grounded citation tags (`[1]`, `[2]`), code blocks, and data tables.
- **Context Rail (Right Side):**
  - **Sources:** Grounded knowledge base documents cited in the answer. Click any source to highlight its citation.
  - **Files Touched:** Workspace documents inspected or modified during the task.
- **Interactive Follow-ups:** Suggested next steps and follow-up prompts to drill deeper.

### Screen 3: Workflow Approvals (Human-in-the-Loop)
- Review critical actions before they execute (destructive edits, bulk deletions, test suite executions).
- Filter tasks by status: *All*, *Pending*, *Approved*, *Rejected*.
- Audit details: Goal summary, proposed file modifications, caller identity, and timestamps.

### Screen 4: Knowledge Library (RAG)
- Starts empty by default so only your organization's documents are indexed. (Set `SEED_SAMPLE_DATA=1` in `.env` if you want to load the demo documents and datasets from `samples/`.)
- Manage the enterprise documents that inform the AI employee.
- Supported file types: `.md`, `.txt`, `.pdf`, `.docx`, `.csv` (up to 5 MB per file).
- Drop new company documents into `knowledge_base/` or upload via the Library UI.
- Click **Rebuild Index** to re-index all semantic vectors in the SQLite vector store.

---

## 3. Core Capabilities & Use Cases

### 📊 Business Analytics & Operations
- *"Analyze monthly_sales.csv and identify our top 3 revenue drivers."*
- *"Calculate current inventory levels and list items below the reorder threshold."*
- *"Generate an executive revenue report and chart."*

### 👥 HR & People Operations
- *"What is our company annual leave and paid time off policy?"*
- *"Summarize standard working hours and remote work guidelines from the handbook."*

### 🛠️ Software Engineering & Architecture
- *"Inspect files in my workspace and summarize the directory structure."*
- *"Run project unit tests and report failing test cases."*
- *"Replace configuration parameters in workspace text files."*

### 🎧 Customer Support & SOPs
- *"What is our standard escalation procedure for tier-2 customer tickets?"*
- *"What are our warranty and refund return windows?"*

---

## 4. Configuration & Security

All settings are configured via the **`.env`** file:

| Variable | Recommended Value | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | `AIzaSy...` | Your Google AI Studio API key |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Primary high-intelligence model |
| `GEMINI_FAKE` | `0` | `0` for live AI; `1` for offline testing |
| `APP_API_KEY` | `<secret-token>` | Bearer token to protect web endpoints |
| `ENV` | `development` / `production` | Set `production` for strict lockdown |

### Automated Backups
To create an instant, non-locking hot backup of your SQLite memory and vector store:
```bash
python scripts/backup_db.py
```
Backups are timestamped and saved to `data/backups/`, keeping the 7 most recent backups by default (`--keep 7`).

---

## 5. Frequently Asked Questions (FAQ)

**Q: Can the AI fabricate facts or company policies?**  
A: No. The platform uses grounded semantic vector retrieval (RAG). If a policy is not documented in `knowledge_base/`, the assistant will explicitly state that the policy is not documented rather than inventing procedures.

**Q: Where are files stored?**  
A: All workspace documents are isolated per user in `workspace/` and database records in `data/memory.db`. No data is sent to external parties other than the configured LLM API.

**Q: How do I change between Light and Dark mode?**  
A: Click the sun/moon icon in the top right corner of the dashboard navigation bar. Your theme preference is preserved across sessions.
