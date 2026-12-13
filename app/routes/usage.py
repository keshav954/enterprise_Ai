"""
Daily Usage & Quota Routes: lets each API key inspect today's request usage,
and lets admins view usage across all keys without exposing secrets.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.config.settings import settings
from app.memory import memory_service
from app.security.guard import is_admin_request, rate_limiter, verify_admin_key, verify_api_key
from app.services.user_excel_service import sync_users_excel

router = APIRouter(
    prefix="/usage",
    tags=["Usage & Quotas"],
    dependencies=[Depends(verify_api_key)],
)


@router.get("", dependencies=[Depends(rate_limiter)])
def get_my_usage(
    request: Request,
    all_keys: bool = Query(False, alias="all", description="Admin-only: include usage across all API keys"),
):
    """Return today's (UTC) request count and daily budget for the authenticated caller."""
    caller_hash = getattr(request.state, "key_hash", "")
    if not caller_hash:
        raise HTTPException(status_code=401, detail="Unauthorized: missing caller key.")

    daily_limit = getattr(request.state, "daily_limit", settings.default_daily_requests)
    own_usage = memory_service.get_daily_usage_for_key(caller_hash, daily_limit)
    payload = {
        "key_id": getattr(request.state, "key_id", "unknown"),
        "key_name": getattr(request.state, "key_name", "unknown"),
        **own_usage,
    }

    if all_keys:
        if not is_admin_request(request):
            raise HTTPException(
                status_code=403,
                detail="Forbidden: Admin privileges required to view all keys' usage.",
            )
        payload["keys"] = memory_service.list_daily_usage_all(settings.default_daily_requests)

    return payload


@router.get("/all", dependencies=[Depends(verify_admin_key), Depends(rate_limiter)])
def get_all_usage():
    """Admin-only view of today's (UTC) request usage across all managed and active keys."""
    return {
        "date": memory_service._utc_today(),
        "default_daily_limit": settings.default_daily_requests,
        "keys": memory_service.list_daily_usage_all(settings.default_daily_requests),
    }


@router.get("/users", dependencies=[Depends(verify_admin_key), Depends(rate_limiter)])
def get_recorded_users():
    """Admin-only view of all unique users recorded in SQLite / Excel along with their usage & data."""
    excel_path = sync_users_excel()
    snapshot = memory_service.get_user_excel_snapshot()
    return {
        "excel_path": str(excel_path),
        "total_users": len(snapshot["users"]),
        "users": snapshot["users"],
    }


@router.get("/users-excel", dependencies=[Depends(verify_admin_key), Depends(rate_limiter)])
def download_users_excel():
    """Admin-only download of the live user records and activity Excel workbook (.xlsx)."""
    excel_path = sync_users_excel()
    return FileResponse(
        str(excel_path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="users_activity.xlsx",
    )
