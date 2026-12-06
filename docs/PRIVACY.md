# Privacy Notice Template

> **Template Notice:** Replace `[COMPANY_NAME]`, `[PRIVACY_CONTACT_EMAIL]`, and `[SERVICE_URL]` with your organization's real details before publishing to end users.

**Last Updated:** 2026-12-06  
**Data Controller:** `[COMPANY_NAME]`  
**Privacy & Deletion Requests:** `[PRIVACY_CONTACT_EMAIL]`  
**Service Address:** `[SERVICE_URL]`

---

## 1. What Data We Store

When you interact with **Enterprise AI Employee**, the platform stores only the data required to run your assistant tasks, documents, and audit trails:

1. **Chat Sessions & Messages:** Your conversation session IDs, user prompts, assistant replies, and timestamps.
2. **Workspace Files & Generated Outputs:** Files you or the assistant create inside your private workspace folder, plus generated Markdown reports and HTML charts.
3. **Workflow Plans & Approvals:** Step plans, human approval/rejection records, verification notes, and workflow logs.
4. **Shared Knowledge Base Documents (Optional):** Files uploaded by administrators into the shared document library and their text/vector embeddings for cited search answers.
5. **Security & Operational Logs:** Standard HTTP metadata (`request_id`, method, route, status code, latency, hashed caller ID / client IP on failed login). **API keys and message bodies are never written to server logs.**

---

## 2. Where Your Data Is Stored

All persistent application data is stored on the server you or `[COMPANY_NAME]` operate:

- **Chat history, sessions, and workflows:** SQLite database (`MEMORY_DB_PATH`, default `data/memory.db`).
- **Workspace files:** Per-key isolated directory (`workspace/<sha256_prefix>/`).
- **Generated reports & charts:** Per-key isolated directory (`reports/<sha256_prefix>/`).
- **Knowledge Base documents & vector index:** Server directories `knowledge_base/` and `data/vectors/vectors.sqlite3`.
- **LLM Processing:** Prompts sent to the assistant are transmitted to Google's Gemini API (unless running offline with `GEMINI_FAKE=1`).

---

## 3. How Long Data Is Kept

- **Chat Messages & Empty Sessions:** Kept automatically for **`CHAT_RETENTION_DAYS`** days (default: **90 days**). Older chat messages are automatically deleted when the server starts and once every 24 hours.
  - *(If the server administrator sets `CHAT_RETENTION_DAYS=0`, chat history is kept indefinitely until deleted manually.)*
- **Workspace Files, Reports & Workflows:** Kept until deleted by you, an administrator, or via the full key-deletion endpoint.
- **Database Backups:** Retained on the host/backup volume according to your backup schedule (default utility keeps the 7 most recent backup snapshots in `data/backups/`).

---

## 4. Who Can See Your Data

- **Key-Based Isolation:** Each API key is hashed with SHA-256, and every chat session, workflow, workspace folder, and generated report is strictly locked to that key's hash. One regular API key cannot view, search, export, or delete another key's private sessions, workflows, or workspace files.
- **Server Administrators:** Authorized administrators (holders of `APP_ADMIN_KEYS` or direct server/host access) can upload shared Knowledge Base documents, manage backups, export chat records (`GET /privacy/export`), and execute full per-key data deletions (`DELETE /privacy/data`).

---

## 5. How to Export or Request Deletion of Your Data

- **Self-Service Chat Export:** Call `GET /privacy/my-chats/export` with your `Authorization: Bearer <your-api-key>` header to download your own chat history in JSON format.
- **Full Account / Key Deletion & Privacy Requests:** Contact **`[PRIVACY_CONTACT_EMAIL]`** with your key identifier (never email your full secret key unless instructed over an encrypted channel) or ask your server administrator to run:
  - **Export:** `GET /privacy/export` (with `key_hash` query parameter or `X-Target-Key` header)
  - **Full Deletion:** `DELETE /privacy/data` (permanently erases all chat sessions, messages, workflows, workspace files, and reports for that key)
