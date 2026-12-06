"""
Gemini Service for Enterprise AI Employee.

Architecture & Concurrency:
- Runs in a single worker process (`--workers 1 --threads 4`).
- Single-worker design is required because in-memory chat session objects (`sessions`)
  and SQLite stores cannot be safely shared across multiple concurrent OS processes
  without lock contention.
- In-memory session objects and ownership are protected across threads with `_sessions_lock`.
- Gemini client is lazy-loaded on demand (app starts fast without crashing when unconfigured).
- Supports `GEMINI_FAKE=1` test double for offline testing (strictly refused in production).
"""
import logging
import os
import threading
import uuid
from collections import OrderedDict
from typing import Any, Dict, Optional

from dotenv import load_dotenv
from fastapi import HTTPException
from google import genai
from google.genai import types

from app.config.settings import is_configured_gemini_key, settings
from app.memory import memory_service
from app.prompts.system_prompt import SYSTEM_PROMPT
from app.tools.company_tools import TOOLS
from app.tools.workspace_tools import (
    current_key_hash,
    get_current_key_hash,
    in_agent_execution,
    set_agent_execution,
    set_current_key_hash,
    wrap_untrusted_data,
)

logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# Default model reference (resolved dynamically from settings.gemini_model at call time)
MODEL_NAME = settings.gemini_model

# Maximum chat sessions
MAX_SESSIONS = settings.max_sessions

# Maximum characters returned by a tool to the model before truncation
MAX_TOOL_OUTPUT_CHARS = 20000

# Store chat sessions, ownership, and per-session locks protected by thread locks
sessions: "OrderedDict[str, Any]" = OrderedDict()
session_owners: Dict[str, str] = {}
_session_locks: Dict[str, threading.Lock] = {}
_sessions_lock = threading.Lock()


def _get_session_lock(session_id: str) -> threading.Lock:
    with _sessions_lock:
        if session_id not in _session_locks:
            if len(_session_locks) > max(32, int(settings.max_sessions or 100) * 4):
                inactive = [
                    sid for sid, lk in _session_locks.items()
                    if sid not in sessions and not lk.locked()
                ]
                for sid in inactive:
                    _session_locks.pop(sid, None)
            _session_locks[session_id] = threading.Lock()
        return _session_locks[session_id]


def _evict_memory_chat(session_id: str) -> None:
    """Remove live in-memory Chat so future messages rebuild cleanly from SQLite."""
    with _sessions_lock:
        sessions.pop(session_id, None)
        session_owners.pop(session_id, None)

TOOL_MAP = {tool.__name__: tool for tool in TOOLS}
MAX_TOOL_LOOPS = 5

_gemini_client = None
_client_lock = threading.Lock()


def is_fake_mode() -> bool:
    """Check if fake Gemini test double is enabled."""
    return settings.gemini_fake or os.getenv("GEMINI_FAKE", "").lower() in ("1", "true", "yes")


def get_gemini_client():
    """
    Returns the Gemini client lazily.
    If GEMINI_FAKE=1, returns FakeGenaiClient (refused in production).
    If no GEMINI_API_KEY is configured, returns None.
    """
    global _gemini_client

    if is_fake_mode():
        if settings.env.strip().lower() == "production":
            raise RuntimeError("GEMINI_FAKE test double is strictly forbidden when ENV=production.")
        from app.services.fake_gemini import FakeGenaiClient
        return FakeGenaiClient()

    api_key = settings.gemini_api_key or os.getenv("GEMINI_API_KEY", "")
    if not is_configured_gemini_key(api_key):
        return None

    with _client_lock:
        if _gemini_client is None:
            _gemini_client = genai.Client(api_key=api_key)
        return _gemini_client


def verify_configured_model_availability(current_settings=None, client=None) -> Optional[bool]:
    """
    Check at startup whether the configured GEMINI_MODEL exists in the API's model list.
    Logs a clear warning if missing; skips silently if no API key/fake client is configured.
    """
    s = current_settings or settings
    active_client = client if client is not None else get_gemini_client()
    if active_client is None:
        return None

    target_model = (s.gemini_model or "").strip().removeprefix("models/")
    try:
        available = [
            getattr(m, "name", "").strip().removeprefix("models/")
            for m in active_client.models.list()
            if getattr(m, "name", "")
        ]
    except Exception as exc:
        logger.warning(
            "Unable to verify configured GEMINI_MODEL '%s' against Gemini API model list: %s",
            s.gemini_model,
            exc,
            extra={"request_id": "startup"},
        )
        return None

    if target_model and target_model not in available:
        logger.warning(
            "⚠️ Configured GEMINI_MODEL '%s' was not found in the Gemini API's available model list. "
            "Run `python scripts/list_models.py` to inspect valid models or update GEMINI_MODEL.",
            s.gemini_model,
            extra={"request_id": "startup"},
        )
        return False

    return True


_UNTRUSTED_DATA_TOOLS = {
    "search_knowledge_base",
    "compare_documents",
    "read_workspace_file",
    "read_workspace_lines",
    "read_multiple_workspace_files",
    "search_text_in_workspace",
    "search_workspace_text",
    "analyze_csv_file",
    "analyze_excel_file",
    "calculate_data_summary",
}


def _is_quota_error(error_msg: str) -> bool:
    upper = error_msg.upper()
    return "RESOURCE_EXHAUSTED" in upper or "429" in upper or "QUOTA" in upper


def _friendly_gemini_failure(
    session_id: str,
    active_model: str,
    error: Exception,
    fallback_candidates: list[str],
    tools_executed: list,
    during_tool_loop: bool = False,
) -> Dict[str, Any]:
    """Build a structured, beginner-friendly failure payload with appropriate HTTP error_status."""
    err_str = str(error)
    suggested_fallback = fallback_candidates[0] if fallback_candidates else "gemini-3.5-flash-lite"
    phase = " during tool execution" if during_tool_loop else ""

    if _is_quota_error(err_str):
        friendly = (
            f"⚠️ **Gemini API Quota Exceeded for `{active_model}`{phase}**\n\n"
            "Your Google Gemini API quota or rate limit has been reached.\n\n"
            "**How to resolve:**\n"
            "- Wait a minute before retrying, or\n"
            "- Replace `GEMINI_API_KEY` in your `.env` file with a key that has available quota, or\n"
            f"- Switch `GEMINI_MODEL` in `.env` (for example `{suggested_fallback}`) and restart."
        )
        return {
            "session_id": session_id,
            "reply": friendly,
            "tools_executed": tools_executed,
            "error_status": 429,
        }

    friendly = (
        f"⚠️ **Google Gemini Service Unavailable (`{active_model}`{phase})**\n\n"
        "Every configured Gemini model failed or is temporarily unavailable.\n\n"
        "**How to resolve:**\n"
        "- Please try your request again in a few moments, or\n"
        f"- Check your network / `GEMINI_API_KEY` and consider setting `GEMINI_MODEL={suggested_fallback}` in `.env`."
    )
    return {
        "session_id": session_id,
        "reply": friendly,
        "tools_executed": tools_executed,
        "error_status": 503,
    }


def execute_tool_call(call) -> str:
    """
    Executes a single tool call from Gemini and returns string output.
    """
    func_name = getattr(call, "name", None)
    if not func_name or func_name not in TOOL_MAP:
        return f"Error: Tool '{func_name}' is not registered."

    func_args = getattr(call, "args", {}) or {}
    if not isinstance(func_args, dict):
        try:
            func_args = dict(func_args)
        except Exception:
            func_args = {}

    token = set_agent_execution(True)
    try:
        tool_fn = TOOL_MAP[func_name]
        result = str(tool_fn(**func_args))
        if func_name in _UNTRUSTED_DATA_TOOLS and "<<<BEGIN_UNTRUSTED_" not in result:
            result = wrap_untrusted_data(result, label="TOOL_DATA", source=func_name)
        return result
    except Exception as e:
        return f"Error executing tool '{func_name}': {str(e)}"
    finally:
        in_agent_execution.reset(token)


def send_message(
    message: str,
    session_id: Optional[str] = None,
    key_hash: str = "",
):
    """
    Send a message to Gemini, handle automatic function execution loops,
    and maintain caller-scoped chat history across sessions.
    """
    if session_id is None:
        session_id = str(uuid.uuid4())

    effective_hash = key_hash or (get_current_key_hash() if settings.env.strip().lower() == "development" else "")
    if not effective_hash:
        raise HTTPException(status_code=401, detail="Unauthorized: missing caller scope.")

    session_lock = _get_session_lock(session_id)
    with session_lock:
        with _sessions_lock:
            # Verify session isolation: reject cross-session access
            if session_id in session_owners and session_owners[session_id] != effective_hash:
                raise HTTPException(status_code=404, detail="Session not found.")

        key_hash_token = set_current_key_hash(effective_hash)
        try:
            # Check database ownership for existing session
            past_history = memory_service.get_history(session_id, key_hash=effective_hash)
            if past_history is None:
                # If session already exists in DB for a different key_hash, reject with 404
                if memory_service.session_exists(session_id):
                    raise HTTPException(status_code=404, detail="Session not found.")

            client = get_gemini_client()
            if client is None:
                raise HTTPException(
                    status_code=503,
                    detail="Gemini API is not configured. Please set GEMINI_API_KEY in the server environment.",
                )

            chat_history = []
            if past_history:
                for item in past_history:
                    role = "user" if item["role"] == "user" else "model"
                    chat_history.append(
                        types.Content(
                            role=role,
                            parts=[types.Part.from_text(text=item["text"])]
                        )
                    )

            active_model = settings.gemini_model
            fallback_candidates = [m for m in settings.fallback_models if m != active_model]

            def _create_chat_for_model(model_name: str):
                return client.chats.create(
                    model=model_name,
                    history=chat_history if chat_history else None,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        tools=TOOLS,
                    ),
                )

            chat = None
            with _sessions_lock:
                if session_id in sessions:
                    sessions.move_to_end(session_id)
                    chat = sessions[session_id]

            try:
                if chat is None:
                    max_sessions = max(1, int(settings.max_sessions or 1))
                    created = _create_chat_for_model(active_model)
                    with _sessions_lock:
                        while len(sessions) >= max_sessions:
                            oldest, _ = sessions.popitem(last=False)
                            session_owners.pop(oldest, None)
                        sessions[session_id] = created
                        session_owners[session_id] = effective_hash
                    chat = created
                response = chat.send_message(message)
            except Exception as e:
                _evict_memory_chat(session_id)
                error_msg = str(e)
                if _is_quota_error(error_msg):
                    return _friendly_gemini_failure(
                        session_id,
                        active_model,
                        e,
                        fallback_candidates,
                        [],
                    )

                fallback_succeeded = False
                last_error: Exception = e
                for fb_model in fallback_candidates:
                    logger.warning(
                        "Model %s failed (%s). Falling back to %s.",
                        active_model,
                        error_msg,
                        fb_model,
                    )
                    try:
                        fallback_chat = _create_chat_for_model(fb_model)
                        response = fallback_chat.send_message(message)
                        with _sessions_lock:
                            max_sessions = max(1, int(settings.max_sessions or 1))
                            while len(sessions) >= max_sessions:
                                oldest, _ = sessions.popitem(last=False)
                                session_owners.pop(oldest, None)
                            sessions[session_id] = fallback_chat
                            session_owners[session_id] = effective_hash
                        chat = fallback_chat
                        active_model = fb_model
                        fallback_succeeded = True
                        break
                    except Exception as fb_err:
                        last_error = fb_err
                        logger.error("Fallback model %s also failed: %s", fb_model, fb_err)

                if not fallback_succeeded:
                    return _friendly_gemini_failure(
                        session_id,
                        active_model,
                        last_error,
                        fallback_candidates,
                        [],
                    )

            tools_executed = []
            loop_count = 0

            # Automatic tool execution loop
            while getattr(response, "function_calls", None) and loop_count < MAX_TOOL_LOOPS:
                loop_count += 1
                function_responses = []

                for call in response.function_calls:
                    tool_name = getattr(call, "name", "unknown")
                    tool_args = getattr(call, "args", {}) or {}
                    result_str = execute_tool_call(call)

                    # Cap tool output returned to model at MAX_TOOL_OUTPUT_CHARS
                    if len(result_str) > MAX_TOOL_OUTPUT_CHARS:
                        result_str = (
                            result_str[:MAX_TOOL_OUTPUT_CHARS]
                            + f"\n... [Truncated: tool output exceeded {MAX_TOOL_OUTPUT_CHARS} characters]"
                        )

                    tools_executed.append({
                        "tool": tool_name,
                        "args": dict(tool_args) if isinstance(tool_args, dict) else str(tool_args),
                        "result_snippet": result_str[:200]
                    })

                    function_responses.append(
                        types.Part.from_function_response(
                            name=tool_name,
                            response={"result": result_str}
                        )
                    )

                if function_responses:
                    try:
                        response = chat.send_message(function_responses)
                    except Exception as e:
                        _evict_memory_chat(session_id)
                        return _friendly_gemini_failure(
                            session_id,
                            active_model,
                            e,
                            fallback_candidates,
                            tools_executed,
                            during_tool_loop=True,
                        )
                else:
                    break

            pending_calls = getattr(response, "function_calls", None)
            if pending_calls:
                # Close pending function_call turn properly with function_response parts before summarizing
                try:
                    limit_responses = [
                        types.Part.from_function_response(
                            name=getattr(c, "name", "tool"),
                            response={"result": "Tool step limit reached. Summarize what you observed without calling additional tools."},
                        )
                        for c in pending_calls
                    ]
                    response = chat.send_message(limit_responses)
                    if getattr(response, "function_calls", None):
                        _evict_memory_chat(session_id)
                except Exception:
                    _evict_memory_chat(session_id)
                    response = None

            reply_text = (getattr(response, "text", None) if response is not None else None) or (
                "Reached maximum tool execution steps; partial tool results have been collected."
            )

            # Persist paired user and model turns only after successful turn completion
            try:
                memory_service.save_message(session_id, "user", message, key_hash=effective_hash)
                memory_service.save_message(session_id, "model", reply_text, key_hash=effective_hash)
            except PermissionError:
                raise HTTPException(status_code=404, detail="Session not found.")

            return {
                "session_id": session_id,
                "reply": reply_text,
                "tools_executed": tools_executed
            }
        finally:
            current_key_hash.reset(key_hash_token)


def list_sessions(key_hash: str = ""):
    """
    Return active and stored sessions scoped to caller's key_hash.
    """
    if not key_hash:
        return {"total_sessions": 0, "session_ids": []}

    stored_sessions = memory_service.get_stored_sessions(key_hash=key_hash)
    with _sessions_lock:
        active_sessions = [
            sid for sid in sessions
            if session_owners.get(sid, "") == key_hash
        ]

    # Combine unique session IDs maintaining order
    combined = list(dict.fromkeys(active_sessions + stored_sessions))
    return {
        "total_sessions": len(combined),
        "session_ids": combined
    }


def clear_session(session_id: str, key_hash: str = ""):
    """
    Delete a chat session from memory and database, respecting caller scoping.
    """
    if not key_hash:
        return {
            "status": "error",
            "message": "Session not found."
        }

    session_lock = _get_session_lock(session_id)
    with session_lock:
        with _sessions_lock:
            if session_id in session_owners and session_owners[session_id] != key_hash:
                return {
                    "status": "error",
                    "message": "Session not found."
                }

            in_memory = session_id in sessions
            if in_memory:
                del sessions[session_id]
            if session_id in session_owners:
                del session_owners[session_id]

        cleared = memory_service.clear_history(session_id, key_hash=key_hash)

    if in_memory or cleared:
        return {
            "status": "success",
            "message": "Session cleared."
        }

    return {
        "status": "error",
        "message": "Session not found."
    }


def get_session_history(session_id: str, key_hash: str = ""):
    """
    Retrieves recorded message history for a session scoped to caller's key_hash.
    """
    if not key_hash:
        return None

    with _sessions_lock:
        if session_id in session_owners and session_owners[session_id] != key_hash:
            return None

    history = memory_service.get_history(session_id, key_hash=key_hash)
    if history is None:
        return None

    return {
        "session_id": session_id,
        "history": history
    }
