"""
User Activity Excel Service for Enterprise AI Employee.
Automatically saves new users and their non-secret usage/data summary into an Excel
workbook (`data/users_activity.xlsx` by default, configurable via USERS_EXCEL_PATH).
"""
from __future__ import annotations

import logging
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Optional

from app.config.settings import PROJECT_ROOT, settings
from app.memory import memory_service
from app.monitoring import redact_secrets

logger = logging.getLogger(__name__)

_excel_lock = threading.Lock()
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_excel_cell(value: Any) -> Any:
    """Redact any accidental secrets and neutralize spreadsheet formula injection."""
    if value is None or isinstance(value, (int, float, bool)):
        return value
    text = redact_secrets(str(value))
    if text and text[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def get_users_excel_path() -> Path:
    """
    Resolve the Excel workbook destination.
    Uses USERS_EXCEL_PATH when customized; otherwise co-locates users_activity.xlsx
    next to the active SQLite memory database (isolated cleanly during tmp_path tests).
    """
    configured = (settings.users_excel_path or "").strip() or "data/users_activity.xlsx"
    if configured != "data/users_activity.xlsx":
        p = Path(configured)
        return p if p.is_absolute() else (PROJECT_ROOT / p)

    default_db = memory_service._resolve_default_db_path()
    active_db = memory_service._current_db_path
    if active_db != default_db:
        return active_db.parent / "users_activity.xlsx"
    return PROJECT_ROOT / "data" / "users_activity.xlsx"


def _autofit_columns(ws) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val_len = len(str(cell.value or ""))
            if val_len > max_len:
                max_len = val_len
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 55)


def sync_users_excel(excel_path: Optional[Path] = None) -> Path:
    """Rebuild the two-sheet Users + Activity_Log Excel workbook atomically from SQLite."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    target_path = Path(excel_path) if excel_path else get_users_excel_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = memory_service.get_user_excel_snapshot()

    wb = Workbook()
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")

    # Sheet 1: Unique Users
    ws_users = wb.active
    ws_users.title = "Users"
    user_headers = [
        "User #",
        "Key ID",
        "User Name",
        "Key Hash Prefix",
        "Role",
        "First Seen (UTC)",
        "Last Seen (UTC)",
        "Total Requests",
        "Total Sessions",
        "Total Messages",
        "Workspace Files",
        "Workspace Size (KB)",
        "Workspace Folder",
        "Last Endpoint",
        "Latest Data / Activity",
    ]
    ws_users.append(user_headers)
    for cell in ws_users[1]:
        cell.font = header_font
        cell.fill = header_fill
    ws_users.freeze_panes = "A2"

    for row in snapshot["users"]:
        ws_users.append(
            [
                row["user_num"],
                _safe_excel_cell(row["key_id"]),
                _safe_excel_cell(row["key_name"]),
                _safe_excel_cell(row["key_hash_prefix"]),
                _safe_excel_cell(row["role"]),
                _safe_excel_cell(row["first_seen_at"]),
                _safe_excel_cell(row["last_seen_at"]),
                row["total_requests"],
                row["total_sessions"],
                row["total_messages"],
                row["workspace_files"],
                row["workspace_kb"],
                _safe_excel_cell(row["workspace_folder"]),
                _safe_excel_cell(row["last_endpoint"]),
                _safe_excel_cell(row["last_action_summary"]),
            ]
        )
    _autofit_columns(ws_users)

    # Sheet 2: Chronological User Activity & Data Log
    ws_act = wb.create_sheet(title="Activity_Log")
    act_headers = [
        "Timestamp (UTC)",
        "Key ID",
        "User Name",
        "Key Hash Prefix",
        "Method",
        "Endpoint",
        "Action / Data Summary",
    ]
    ws_act.append(act_headers)
    for cell in ws_act[1]:
        cell.font = header_font
        cell.fill = header_fill
    ws_act.freeze_panes = "A2"

    for act in snapshot["activities"]:
        ws_act.append(
            [
                _safe_excel_cell(act["recorded_at"]),
                _safe_excel_cell(act["key_id"]),
                _safe_excel_cell(act["key_name"]),
                _safe_excel_cell(act["key_hash_prefix"]),
                _safe_excel_cell(act["method"]),
                _safe_excel_cell(act["endpoint"]),
                _safe_excel_cell(act["data_summary"]),
            ]
        )
    _autofit_columns(ws_act)

    tmp_path = target_path.with_name(f".{target_path.stem}.{uuid.uuid4().hex[:8]}.tmp.xlsx")
    with _excel_lock:
        try:
            wb.save(str(tmp_path))
            os.replace(str(tmp_path), str(target_path))
        except PermissionError:
            logger.warning(
                "Could not overwrite '%s' because it is locked (likely open in Excel). SQLite data is still saved.",
                target_path.name,
            )
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
            raise

    return target_path


def record_user_usage(
    key_hash: str,
    key_id: str = "",
    key_name: str = "",
    is_admin: bool = False,
    method: str = "GET",
    endpoint: str = "/",
    data_summary: str = "",
    skip_request_increment: bool = False,
) -> Optional[Path]:
    """
    Record a user access or data event in SQLite and sync the Excel log workbook.
    Never fails the caller's primary API request on Excel I/O warnings.
    """
    try:
        memory_service.record_app_user_activity(
            key_hash=key_hash,
            key_id=key_id,
            key_name=key_name,
            is_admin=is_admin,
            method=method,
            endpoint=endpoint,
            data_summary=data_summary,
            skip_request_increment=skip_request_increment,
        )
        return sync_users_excel()
    except Exception as exc:
        logger.warning("Failed to record user Excel entry: %s", exc)
        return None


def record_request_user_data(request: Any, data_summary: str) -> None:
    """Record a meaningful user data event from a FastAPI Request without double-counting requests."""
    if request is None:
        return
    key_hash = getattr(request.state, "key_hash", "")
    if not key_hash:
        return
    record_user_usage(
        key_hash=key_hash,
        key_id=getattr(request.state, "key_id", ""),
        key_name=getattr(request.state, "key_name", ""),
        is_admin=bool(getattr(request.state, "is_admin", False)),
        method=getattr(request, "method", "POST"),
        endpoint=getattr(getattr(request, "url", None), "path", "/"),
        data_summary=data_summary,
        skip_request_increment=True,
    )
