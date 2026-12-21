"""
Enterprise Security Guards: API Key Authentication & Rate Limiting.
"""
import contextvars
import hashlib
import logging
import secrets
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from fastapi import Header, HTTPException, Request

from app.config.settings import settings
from app.memory import memory_service
from app.services.user_excel_service import record_user_usage
from app.tools.workspace_tools import set_current_key_hash

logger = logging.getLogger(__name__)

current_admin_status: contextvars.ContextVar[bool] = contextvars.ContextVar("current_admin_status", default=False)
_rate_lock = threading.Lock()
_rate_limits: Dict[str, List[float]] = defaultdict(list)
_heavy_rate_limits: Dict[str, List[float]] = defaultdict(list)
_auth_failure_limits: Dict[str, List[float]] = defaultdict(list)
_MAX_TRACKER_KEYS = 512


def _normalized_env() -> str:
    return settings.env.strip().lower()


def set_current_admin(is_admin: bool):
    """Sets whether the current caller has admin privileges."""
    return current_admin_status.set(bool(is_admin))


def get_current_admin() -> bool:
    """Returns whether the current caller has admin privileges."""
    return current_admin_status.get()


def is_admin_key_string(provided_key: str) -> bool:
    """Checks whether a given key string is an authorized admin key (env or SQLite DB)."""
    if not settings.all_api_keys and not _has_db_keys() and _normalized_env() == "development":
        return True
    if not provided_key:
        return False
    if any(secrets.compare_digest(provided_key, ak) for ak in settings.admin_keys):
        return True
    candidate_hash = hashlib.sha256(provided_key.encode("utf-8")).hexdigest()
    try:
        db_rec = memory_service.get_active_api_key_by_hash(candidate_hash)
        return bool(db_rec and db_rec.get("is_admin"))
    except Exception:
        return False


def _has_db_keys() -> bool:
    try:
        return memory_service.has_active_db_keys()
    except Exception:
        return False


def _enforce_daily_quota(
    request: Request,
    key_hash: str,
    key_id: str,
    key_name: str,
    daily_limit: int,
) -> None:
    """Enforce per-key daily UTC request limit unless inspecting /usage endpoints."""
    if request.url.path in ("/usage", "/usage/all"):
        return
    quota = memory_service.consume_daily_request_quota(
        key_hash=key_hash,
        daily_limit=daily_limit,
        key_id=key_id,
        key_name=key_name,
    )
    request.state.daily_usage = quota
    if not quota["allowed"]:
        now = datetime.now(timezone.utc)
        next_midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        retry_after = max(1, int((next_midnight - now).total_seconds()))
        raise HTTPException(
            status_code=429,
            detail=f"Daily request limit exceeded ({daily_limit} requests/day). Quota resets at 00:00 UTC.",
            headers={"Retry-After": str(retry_after)},
        )


def is_admin_request(request: Request) -> bool:
    """Checks whether the request is authenticated with an admin key."""
    if not settings.all_api_keys and not _has_db_keys() and _normalized_env() == "development":
        return True
    if hasattr(request.state, "is_admin"):
        return bool(request.state.is_admin)
    provided_key = getattr(request.state, "api_key", None)
    return is_admin_key_string(provided_key or "")


def _prune_stale_callers(tracker: Dict[str, List[float]], window_start: float) -> None:
    """Sweep inactive caller buckets when tracker grows large to prevent unbounded memory growth."""
    if len(tracker) <= _MAX_TRACKER_KEYS:
        return
    stale = [k for k, ts_list in tracker.items() if not any(t > window_start for t in ts_list)]
    for k in stale:
        tracker.pop(k, None)
    if len(tracker) > _MAX_TRACKER_KEYS:
        excess = len(tracker) - _MAX_TRACKER_KEYS
        for k in sorted(tracker, key=lambda key: max(tracker[key]) if tracker[key] else 0.0)[:excess]:
            tracker.pop(k, None)


def _check_and_consume_limits(
    caller_id: str,
    checks: List[Tuple[int, Dict[str, List[float]]]],
) -> bool:
    """Atomically verify all sliding-window rate limits before consuming quota."""
    now = time.monotonic()
    window_start = now - 60.0

    with _rate_lock:
        pruned_lists: List[Tuple[int, Dict[str, List[float]], List[float]]] = []
        for limit, tracker in checks:
            if limit <= 0:
                continue
            timestamps = [t for t in tracker[caller_id] if t > window_start]
            if timestamps:
                tracker[caller_id] = timestamps
            else:
                tracker.pop(caller_id, None)
            _prune_stale_callers(tracker, window_start)

            if len(timestamps) >= limit:
                oldest_in_window = timestamps[0]
                retry_after = max(1, int(oldest_in_window + 60.0 - now + 0.999))
                raise HTTPException(
                    status_code=429,
                    detail=f"Rate limit exceeded: maximum {limit} requests per minute.",
                    headers={"Retry-After": str(retry_after)},
                )
            pruned_lists.append((limit, tracker, timestamps))

        for _, tracker, timestamps in pruned_lists:
            timestamps.append(now)
            tracker[caller_id] = timestamps

    return True


async def verify_api_key(
    request: Request,
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> str:
    """
    Validates API authorization key or portal session token using constant-time comparison.
    Requires header: 'Authorization: Bearer <key_or_session_token>'
    Accepts keys configured in APP_API_KEY, API_AUTH_TOKEN, APP_ADMIN_KEYS, managed CLI keys,
    and portal user session tokens ('eai_usr_...').
    """
    valid_keys = settings.all_api_keys
    has_db_keys = _has_db_keys()
    env = _normalized_env()
    is_production = env == "production"

    if is_production and not valid_keys and not has_db_keys:
        raise RuntimeError("Production mode requires APP_API_KEY or managed DB keys to be configured.")

    provided_key = ""
    if authorization and len(authorization) >= 7 and authorization[:7].lower() == "bearer ":
        provided_key = authorization[7:].strip()

    def _resolve_user_session(token: str) -> Optional[dict]:
        if not token:
            return None
        try:
            t_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            return memory_service.get_active_user_session_by_hash(t_hash)
        except Exception:
            return None

    def _apply_user_session_context(user_sess: dict) -> str:
        tenant_hash = user_sess["tenant_hash"]
        daily_limit = settings.default_daily_requests
        is_admin = bool(user_sess.get("is_admin"))
        key_id = f"user:{user_sess['user_id']}"
        key_name = f"{user_sess['full_name']} ({user_sess['email']})"

        request.state.key_hash = tenant_hash
        request.state.key_id = key_id
        request.state.key_name = key_name
        request.state.daily_limit = daily_limit
        request.state.api_key = provided_key
        request.state.is_admin = is_admin
        request.state.user_account = {
            "id": user_sess["user_id"],
            "full_name": user_sess["full_name"],
            "email": user_sess["email"],
        }
        set_current_key_hash(tenant_hash)
        set_current_admin(is_admin)
        _enforce_daily_quota(request, tenant_hash, key_id, key_name, daily_limit)
        if not getattr(request.state, "_user_recorded_this_req", False):
            request.state._user_recorded_this_req = True
            record_user_usage(
                key_hash=tenant_hash,
                key_id=key_id,
                key_name=key_name,
                is_admin=is_admin,
                method=request.method,
                endpoint=request.url.path,
            )
        return tenant_hash

    client_ip = request.client.host if request.client else "unknown"

    def _record_auth_failure_and_raise(status_detail: str) -> None:
        auth_limit = settings.effective_rate_limit
        if auth_limit > 0:
            _check_and_consume_limits(f"auth_fail:{client_ip}", [(auth_limit, _auth_failure_limits)])
        raise HTTPException(
            status_code=401,
            detail=status_detail,
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not valid_keys and not has_db_keys:
        if env != "development":
            raise HTTPException(
                status_code=500,
                detail=f"Open access is forbidden in '{settings.env}' mode without APP_API_KEY.",
            )
        if provided_key:
            user_sess = _resolve_user_session(provided_key)
            if user_sess is not None:
                return _apply_user_session_context(user_sess)
            if provided_key.startswith("eai_usr_"):
                _record_auth_failure_and_raise("Unauthorized: Session expired or signed out. Please sign in again.")

        # Development mode without keys configured: allow open access with default dev hash
        dev_hash = "dev_default"
        daily_limit = settings.default_daily_requests
        request.state.key_hash = dev_hash
        request.state.key_id = "dev_default"
        request.state.key_name = "dev_default"
        request.state.daily_limit = daily_limit
        request.state.is_admin = True
        set_current_key_hash(dev_hash)
        set_current_admin(True)
        _enforce_daily_quota(request, dev_hash, "dev_default", "dev_default", daily_limit)
        if not getattr(request.state, "_user_recorded_this_req", False):
            request.state._user_recorded_this_req = True
            record_user_usage(
                key_hash=dev_hash,
                key_id="dev_default",
                key_name="dev_default",
                is_admin=True,
                method=request.method,
                endpoint=request.url.path,
            )
        return dev_hash

    if not authorization or len(authorization) < 7 or authorization[:7].lower() != "bearer ":
        logger.warning(
            "Security event: Missing or malformed Authorization header from IP %s on %s %s",
            client_ip,
            request.method,
            request.url.path,
            extra={"request_id": getattr(request.state, "request_id", "-")},
        )
        _record_auth_failure_and_raise(
            "Unauthorized: Missing or invalid Authorization header. Expected 'Bearer <key>'."
        )

    matched_env = any(secrets.compare_digest(provided_key, vk) for vk in valid_keys)
    key_hash = hashlib.sha256(provided_key.encode("utf-8")).hexdigest()
    db_record = None
    user_sess = None
    if not matched_env and provided_key:
        try:
            db_record = memory_service.get_active_api_key_by_hash(key_hash)
        except Exception:
            db_record = None
        if db_record is None:
            user_sess = _resolve_user_session(provided_key)

    if user_sess is not None:
        return _apply_user_session_context(user_sess)

    if not matched_env and db_record is None:
        logger.warning(
            "Security event: Failed authentication attempt with invalid API key from IP %s on %s %s",
            client_ip,
            request.method,
            request.url.path,
            extra={"request_id": getattr(request.state, "request_id", "-")},
        )
        _record_auth_failure_and_raise("Unauthorized: Invalid API key.")

    is_admin = (
        any(secrets.compare_digest(provided_key, ak) for ak in settings.admin_keys)
        or bool(db_record and db_record.get("is_admin"))
    )
    db_limit = db_record.get("daily_request_limit") if db_record else None
    daily_limit = max(0, int(db_limit)) if db_limit is not None else settings.default_daily_requests
    request.state.key_hash = key_hash
    request.state.key_id = f"db:{db_record['id']}" if db_record else f"env:{key_hash[:8]}"
    request.state.key_name = db_record["name"] if db_record else "env"
    request.state.db_daily_limit = db_limit
    request.state.daily_limit = daily_limit
    request.state.api_key = provided_key
    request.state.is_admin = is_admin
    set_current_key_hash(key_hash)
    set_current_admin(is_admin)
    _enforce_daily_quota(request, key_hash, request.state.key_id, request.state.key_name, daily_limit)
    if not getattr(request.state, "_user_recorded_this_req", False):
        request.state._user_recorded_this_req = True
        record_user_usage(
            key_hash=key_hash,
            key_id=request.state.key_id,
            key_name=request.state.key_name,
            is_admin=is_admin,
            method=request.method,
            endpoint=request.url.path,
        )
    return key_hash


async def verify_admin_key(
    request: Request,
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> str:
    """
    Validates that the caller has admin permissions.
    Raises 401 if unauthorized, 403 if valid non-admin key.
    """
    key_hash = await verify_api_key(request, authorization)
    if not is_admin_request(request):
        client_ip = request.client.host if request.client else "unknown"
        logger.warning(
            "Security event: Non-admin caller '%s...' denied admin access from IP %s on %s %s",
            key_hash[:8],
            client_ip,
            request.method,
            request.url.path,
            extra={"request_id": getattr(request.state, "request_id", "-")},
        )
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Admin privileges required for this operation.",
        )
    set_current_admin(True)
    return key_hash


# Backward-compatible alias
verify_api_token = verify_api_key


def reset_rate_limits():
    """Clears all rate-limit tracking buckets cleanly (for tests)."""
    with _rate_lock:
        _rate_limits.clear()
        _heavy_rate_limits.clear()
        _auth_failure_limits.clear()


def consume_auth_failure_limit(request: Request) -> None:
    """Enforce brute-force throttling per client IP after failed sign-in attempts."""
    client_ip = request.client.host if request.client else "unknown"
    auth_limit = settings.effective_rate_limit
    if auth_limit > 0:
        _check_and_consume_limits(f"auth_fail:{client_ip}", [(auth_limit, _auth_failure_limits)])


def _caller_id(request: Request) -> str:
    caller_id = getattr(request.state, "key_hash", None)
    if not caller_id:
        caller_id = request.client.host if request.client else "unknown"
    return caller_id


async def rate_limiter(request: Request) -> bool:
    """
    In-memory sliding-window rate limiter per API key (or client IP fallback).
    Returns HTTP 429 with Retry-After header when rate limit is exceeded.
    """
    return _check_and_consume_limits(
        _caller_id(request),
        [(settings.effective_rate_limit, _rate_limits)],
    )


async def heavy_rate_limiter(request: Request) -> bool:
    """
    Strict sliding-window rate limiter for expensive operations (upload, rebuild, run-tests).
    Checks both heavy and standard limits atomically so rejected requests do not burn standard quota.
    """
    return _check_and_consume_limits(
        _caller_id(request),
        [
            (settings.effective_heavy_rate_limit, _heavy_rate_limits),
            (settings.effective_rate_limit, _rate_limits),
        ],
    )
