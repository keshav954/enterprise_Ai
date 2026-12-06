"""
Regression tests for Stage 2: SQLite connection closing, async/streaming uploads,
RAG locking & metadata re-indexing, Excel/code tools, workflow SQLite persistence,
and Gemini placeholder/concurrency/tool-loop reliability.
"""
import io
import sqlite3
import warnings
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest
from docx import Document
from fastapi.testclient import TestClient

import app.rag.vector_store as vector_store
from app.config.settings import is_configured_gemini_key, settings
from app.main import app
from app.memory import memory_service
from app.rag import document_loader
from app.rag.rag_service import knowledge_base_stats
from app.services import gemini_service
from app.services.gemini_service import MAX_TOOL_LOOPS, execute_tool_call
from app.tools import workflow_tools
from app.tools.code_tools import read_workspace_lines
from app.tools.data_tools import analyze_csv_file, analyze_excel_file
from app.tools.workspace_tools import get_workspace_dir, set_current_key_hash, write_workspace_file

client = TestClient(app)

ADMIN_KEY = "stage2-admin-secret-key-1234567890"


@pytest.fixture(autouse=True)
def _clean_stage2(monkeypatch):
    monkeypatch.setattr(settings, "env", "development")
    monkeypatch.setattr(settings, "app_api_key", "")
    monkeypatch.setattr(settings, "app_admin_keys", "")
    yield


def test_memory_service_closes_sqlite_connections_without_resource_warnings(tmp_path):
    db_file = tmp_path / "clean_close.db"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        memory_service.set_db_path(db_file)
        memory_service.save_message("s-clean-01", "user", "hi", key_hash="h1")
        assert len(memory_service.get_history("s-clean-01", key_hash="h1")) == 1
        assert memory_service.session_exists("s-clean-01") is True
        assert "s-clean-01" in memory_service.get_stored_sessions(key_hash="h1")
        assert memory_service.clear_history("s-clean-01", key_hash="h1") is True
        import gc
        gc.collect()

    sqlite_warnings = [w for w in caught if issubclass(w.category, ResourceWarning) and "sqlite" in str(w.message).lower()]
    assert sqlite_warnings == []


def test_upload_enforces_size_limit_and_list_documents_rglob(monkeypatch, tmp_path):
    from app.routes import knowledge_base as kb_route

    monkeypatch.setattr(settings, "app_api_key", ADMIN_KEY)
    monkeypatch.setattr(settings, "app_admin_keys", ADMIN_KEY)
    monkeypatch.setattr(kb_route, "MAX_UPLOAD_BYTES", 1024)
    monkeypatch.setattr(kb_route, "UPLOAD_CHUNK_BYTES", 256)
    hdr = {"Authorization": f"Bearer {ADMIN_KEY}"}

    oversized = io.BytesIO(b"A" * 2048)
    res_413 = client.post(
        "/knowledge-base/upload",
        headers=hdr,
        files={"file": ("too_big.md", oversized, "text/markdown")},
    )
    assert res_413.status_code == 413

    # Nested document appears in /knowledge-base/documents via rglob("*")
    sub = document_loader.KNOWLEDGE_BASE_DIR / "nested"
    sub.mkdir(parents=True, exist_ok=True)
    (sub / "nested_guide.md").write_text("# Nested\nSubdirectory policy doc.", encoding="utf-8")

    res_docs = client.get("/knowledge-base/documents", headers=hdr)
    assert res_docs.status_code == 200
    filenames = [d["filename"] for d in res_docs.json()["documents"]]
    assert "nested/nested_guide.md" in filenames


def test_vector_store_reindexes_on_model_mismatch_and_stats_skip_reparse(monkeypatch, seed_kb_samples):
    class Dim384Model:
        def encode(self, texts, show_progress_bar=False):
            return np.ones((len(texts), 384), dtype=np.float32)

    monkeypatch.setattr(vector_store, "get_embedding_model", lambda: Dim384Model())
    vector_store.build_vector_index()

    # Once indexed, knowledge_base_stats must not call build_documents() again
    monkeypatch.setattr(
        "app.rag.document_loader.build_documents",
        lambda: (_ for _ in ()).throw(AssertionError("Should not re-parse files when index already populated")),
    )
    stats = knowledge_base_stats()
    assert stats["documents"] >= 1
    assert stats["chunks"] >= 1

    # Simulate model/dimension metadata mismatch -> search auto-rebuilds
    with closing(sqlite3.connect(str(vector_store._get_db_path()))) as conn:
        conn.execute("UPDATE index_metadata SET value = 'old-model' WHERE key = 'embedding_model'")
        conn.commit()

    results = vector_store.search_vector_store("company handbook")
    assert len(results) >= 1


def test_docx_tables_and_csv_truncation_and_error_skip(tmp_path):
    # DOCX with paragraph + table
    doc = Document()
    doc.add_paragraph("Header text")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "SKU-900"
    table.cell(0, 1).text = "InStock"
    docx_path = tmp_path / "table_doc.docx"
    doc.save(str(docx_path))

    extracted = document_loader.extract_docx_text(docx_path)
    assert "Header text" in extracted
    assert "SKU-900 | InStock" in extracted

    # CSV > 100 rows shows exact remaining count
    rows_csv = ["id,name"] + [f"{i},item{i}" for i in range(1, 126)]
    big_csv = tmp_path / "big.csv"
    big_csv.write_text("\n".join(rows_csv), encoding="utf-8")
    csv_text = document_loader.extract_csv_text(big_csv)
    assert "... and 25 more rows in dataset." in csv_text


def test_excel_csv_code_tools_fixes():
    set_current_key_hash("stage2_tools_hash")
    ws = get_workspace_dir()

    # Real Excel workbook profiled directly
    df_xl = pd.DataFrame({"Dept": ["Ops", "Eng"], "Budget": [1000, 2500]})
    xl_path = ws / "budgets.xlsx"
    df_xl.to_excel(xl_path, index=False)
    xl_res = analyze_excel_file("budgets.xlsx")
    assert "Excel Workbook: `budgets.xlsx`" in xl_res
    assert "`Budget`" in xl_res
    assert "Error reading CSV" not in xl_res

    # Header-only CSV (0 rows) has no nan%
    (ws / "empty_rows.csv").write_text("col_a,col_b\n", encoding="utf-8")
    empty_res = analyze_csv_file("empty_rows.csv")
    assert "0.0%" in empty_res
    assert "nan%" not in empty_res.lower()

    # read_multiple_workspace_files works via **kwargs (tool call style)
    write_workspace_file("f1.txt", "alpha")
    write_workspace_file("f2.txt", "beta\ngamma\ndelta")
    call = MagicMock()
    call.name = "read_multiple_workspace_files"
    call.args = {"filenames": ["f1.txt", "f2.txt"]}
    multi_out = execute_tool_call(call)
    assert "alpha" in multi_out and "beta" in multi_out

    # Negative end index rejected
    assert "Invalid line range" in read_workspace_lines("f2.txt", 1, -1)


def test_workflows_sqlite_persistence_and_blank_goal_rejected():
    res_blank = client.post("/workflows/plan", json={"goal": "   "})
    assert res_blank.status_code == 422

    plan = client.post("/workflows/plan", json={"goal": "Persist across restart"}).json()
    task_id = plan["task_id"]

    # Simulate process restart: clear in-memory cache and reset _loaded_db_path
    with workflow_tools._workflows_lock:
        workflow_tools._WORKFLOWS.clear()
        workflow_tools._loaded_db_path = None

    fetched = client.get(f"/workflows/tasks/{task_id}")
    assert fetched.status_code == 200
    assert fetched.json()["details"]["goal"] == "Persist across restart"

    # Analytics 404 / 400 on invalid inputs
    assert client.post("/analytics/analyze", json={"filename": "missing_dataset.csv"}).status_code == 404
    assert client.post(
        "/analytics/calculate",
        json={"filename": "monthly_sales.csv", "group_by": "NoSuchCol", "metric_column": "Revenue", "operation": "sum"},
    ).status_code == 400


def test_placeholder_gemini_key_and_tool_loop_exhaustion_and_no_orphan_turns(monkeypatch):
    assert is_configured_gemini_key("") is False
    assert is_configured_gemini_key("your_gemini_api_key_here") is False
    assert is_configured_gemini_key("AIzaSyRealLookingKey123456") is True

    # Placeholder key reports gemini_configured=False and /chat -> 503
    monkeypatch.setattr(settings, "gemini_fake", False)
    monkeypatch.setenv("GEMINI_FAKE", "0")
    monkeypatch.setattr(settings, "gemini_api_key", "your_gemini_api_key_here")
    gemini_service._gemini_client = None

    health = client.get("/health").json()
    assert health["gemini_configured"] is False
    assert client.post("/chat", json={"message": "hello"}).status_code == 503

    # MAX_TOOL_LOOPS exhaustion + MAX_SESSIONS=0 guard + no orphan turns on 503
    monkeypatch.setattr(settings, "max_sessions", 0)
    calls_made = []

    class LoopChat:
        def send_message(self, msg):
            calls_made.append(msg)
            if isinstance(msg, list):
                for part in msg:
                    fn_resp = getattr(part, "function_response", None)
                    resp_data = getattr(fn_resp, "response", {}) if fn_resp else {}
                    if isinstance(resp_data, dict) and "Tool step limit reached" in str(resp_data.get("result", "")):
                        return SimpleNamespace(text="Summary after tool limit.", function_calls=None)
            elif isinstance(msg, str) and "Tool step limit reached" in msg:
                return SimpleNamespace(text="Summary after tool limit.", function_calls=None)
            fc = SimpleNamespace(name="get_company_info", args={})
            return SimpleNamespace(text=None, function_calls=[fc])

    class LoopClient:
        def __init__(self):
            self.chats = SimpleNamespace(create=lambda **kw: LoopChat())
            self.models = SimpleNamespace(list=lambda: [])

    monkeypatch.setattr(gemini_service, "get_gemini_client", lambda: LoopClient())
    res = gemini_service.send_message("Run tool loop", session_id="loop-test-sess-01", key_hash="h_loop")
    assert "Summary after tool limit" in res["reply"]
    assert len(res["tools_executed"]) == MAX_TOOL_LOOPS

    # 503 failure must not store orphan user message
    class Fail503Chat:
        def send_message(self, _msg):
            raise RuntimeError("503 UNAVAILABLE")

    class FailClient:
        def __init__(self):
            self.chats = SimpleNamespace(create=lambda **kw: Fail503Chat())

    monkeypatch.setattr(settings, "gemini_fallback_models", "")
    monkeypatch.setattr(gemini_service, "get_gemini_client", lambda: FailClient())
    fail_res = gemini_service.send_message("Failing prompt", session_id="fail-503-sess-01", key_hash="h_fail")
    assert "Unavailable" in fail_res["reply"]
    assert memory_service.get_history("fail-503-sess-01", key_hash="h_fail") is None


def test_wedged_tool_loop_evicts_chat_lru_and_empty_upload_preserves_index(monkeypatch, seed_kb_samples):
    from pydantic import ValidationError

    from app.models.chat_models import ChatRequest

    # 1. Dynamic MAX_MESSAGE_CHARS in validation message
    monkeypatch.setattr(settings, "max_message_chars", 123)
    with pytest.raises(ValidationError, match="123 characters"):
        ChatRequest(message="   ")

    # 2. Empty upload returns 400 and preserves existing vector index
    class Dim384Model:
        def encode(self, texts, show_progress_bar=False):
            return np.ones((len(texts), 384), dtype=np.float32)

    monkeypatch.setattr(vector_store, "get_embedding_model", lambda: Dim384Model())
    before_build = vector_store.build_vector_index()
    assert before_build["vector_count"] > 0

    monkeypatch.setattr(settings, "app_api_key", ADMIN_KEY)
    monkeypatch.setattr(settings, "app_admin_keys", ADMIN_KEY)
    hdr = {"Authorization": f"Bearer {ADMIN_KEY}"}
    empty_res = client.post(
        "/knowledge-base/upload",
        headers=hdr,
        files={"file": ("empty_upload.txt", io.BytesIO(b"   \n  "), "text/plain")},
    )
    assert empty_res.status_code == 400
    assert not (document_loader.KNOWLEDGE_BASE_DIR / "empty_upload.txt").exists()
    assert vector_store._vector_count() == before_build["vector_count"]

    # 3. Workflow endpoint bounds check
    assert client.get("/workflows/tasks/bad!id", headers=hdr).status_code == 422
    assert client.post("/workflows/tasks/wf-12345678/verify", headers=hdr, json={"verification_criteria": "  "}).status_code == 422

    # 4. Excel invalid sheet & file handle closing (unlink succeeds immediately on Windows)
    set_current_key_hash("excel_close_hash")
    xl_path = get_workspace_dir() / "multi_close.xlsx"
    pd.DataFrame({"A": [1, 2]}).to_excel(xl_path, sheet_name="Summary", index=False)
    assert "not found" in analyze_excel_file("multi_close.xlsx", sheet_name="MissingSheet")
    assert "Excel Workbook" in analyze_excel_file("multi_close.xlsx", sheet_name="Summary")
    xl_path.unlink()

    # 5. Mid-loop 429 evicts live chat session + LRU keeps active session
    gemini_service.sessions.clear()
    gemini_service.session_owners.clear()

    class MidLoop429Chat:
        def send_message(self, msg):
            if isinstance(msg, list):
                raise RuntimeError("429 RESOURCE_EXHAUSTED mid-loop")
            return SimpleNamespace(text=None, function_calls=[SimpleNamespace(name="get_company_info", args={})])

    class MidLoopClient:
        def __init__(self):
            self.chats = SimpleNamespace(create=lambda **kw: MidLoop429Chat())

    monkeypatch.setattr(gemini_service, "get_gemini_client", lambda: MidLoopClient())
    res_mid = gemini_service.send_message("Trigger mid-loop", session_id="midloop-429-sess", key_hash="h_lru")
    assert "Quota Exceeded" in res_mid["reply"]
    assert "midloop-429-sess" not in gemini_service.sessions

    # LRU check: touch s1 so s2 becomes least-recently-used and gets evicted before s1 when s3 arrives
    monkeypatch.setattr(settings, "max_sessions", 2)

    class SimpleOkChat:
        def send_message(self, _msg):
            return SimpleNamespace(text="ok", function_calls=None)

    monkeypatch.setattr(
        gemini_service,
        "get_gemini_client",
        lambda: SimpleNamespace(chats=SimpleNamespace(create=lambda **kw: SimpleOkChat())),
    )
    gemini_service.send_message("m1", session_id="lru-sess-0001", key_hash="h_lru")
    gemini_service.send_message("m2", session_id="lru-sess-0002", key_hash="h_lru")
    gemini_service.send_message("m1 again", session_id="lru-sess-0001", key_hash="h_lru")
    gemini_service.send_message("m3", session_id="lru-sess-0003", key_hash="h_lru")
    assert "lru-sess-0001" in gemini_service.sessions
    assert "lru-sess-0003" in gemini_service.sessions
    assert "lru-sess-0002" not in gemini_service.sessions

