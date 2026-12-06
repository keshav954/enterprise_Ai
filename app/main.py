import logging
import os
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.config.settings import is_configured_gemini_key, settings
from app.memory.memory_service import has_active_db_keys, purge_expired_messages
from app.rag.rag_service import seed_sample_data
from app.rag.vector_store import startup_vector_index_check
from app.routes.analytics import router as analytics_router
from app.routes.chat import router as chat_router
from app.routes.knowledge_base import router as knowledge_base_router
from app.routes.privacy import router as privacy_router
from app.routes.usage import router as usage_router
from app.routes.workflows import router as workflows_router
from app.security.guard import is_admin_request, rate_limiter, verify_api_key
from app.services.gemini_service import verify_configured_model_availability
from app.tools.company_tools import TOOLS


class RequestIdFilter(logging.Filter):
    """Ensures every log record contains a request_id attribute to prevent format KeyError."""
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = "-"
        return True


# Configure structured logging
root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)
log_formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s (request_id=%(request_id)s): %(message)s")
log_filter = RequestIdFilter()

if not root_logger.handlers:
    stream_handler = logging.StreamHandler()
    stream_handler.addFilter(log_filter)
    stream_handler.setFormatter(log_formatter)
    root_logger.addHandler(stream_handler)
else:
    for handler in root_logger.handlers:
        handler.addFilter(log_filter)
        handler.setFormatter(log_formatter)

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
REQUEST_ID_REGEX = re.compile(r"^[A-Za-z0-9._-]{1,64}\Z")
PLACEHOLDER_SUBSTRINGS = ["your_", "change", "example", "secret_api_key"]


def validate_startup_security(current_settings=None):
    """
    Validates startup configuration and security guards.
    - Open access (no keys) is strictly prohibited unless ENV is explicitly 'development'.
    - In production, refuses to run if any API key is empty, shorter than 24 characters,
      or contains placeholder patterns ('your_', 'change', 'example', 'secret_api_key').
    - In development, logs a loud warning for open access or insecure keys.
    """
    s = current_settings or settings
    env = s.env.strip().lower()
    if env == "prod":
        raise RuntimeError("Invalid ENV='prod'. Use ENV=production instead of 'prod'.")
    is_prod = env == "production"
    valid_keys = s.all_api_keys

    # Guard 1: Open access (no keys) must only be allowed when ENV is explicitly "development"
    if not valid_keys:
        if is_prod:
            raise RuntimeError("Production mode requires APP_API_KEY to be configured.")
        if env != "development":
            raise RuntimeError(
                f"Open access (no API keys configured) is forbidden in '{s.env}' mode. "
                "Open access is only permitted when ENV is explicitly 'development'."
            )
        logger.warning(
            "⚠️ SECURITY WARNING: Server is running with open access (no API keys configured). "
            "Anyone on your network can access endpoints. Configure APP_API_KEY for production!",
            extra={"request_id": "startup"},
        )
        return

    # Check all configured API keys (including separately configured admin keys)
    all_keys = list(valid_keys)

    for key in all_keys:
        stripped_key = key.strip()
        if not stripped_key:
            if is_prod:
                raise RuntimeError("Production API key cannot be empty.")
            logger.warning(
                "⚠️ SECURITY WARNING: Configured API key is empty.",
                extra={"request_id": "startup"},
            )
            continue

        if len(stripped_key) < 24:
            msg = f"API key '{stripped_key[:6]}...' is shorter than 24 characters (length {len(stripped_key)})."
            if is_prod:
                raise RuntimeError(
                    f"Production API key must be at least 24 characters long: {msg} "
                    'Generate a safe key using python -c "import secrets; print(secrets.token_urlsafe(32))".'
                )
            logger.warning(
                f"⚠️ SECURITY WARNING: {msg} Keys should be at least 24 characters in production.",
                extra={"request_id": "startup"},
            )

        key_lower = stripped_key.lower()
        for placeholder in PLACEHOLDER_SUBSTRINGS:
            if placeholder in key_lower:
                msg = f"API key '{stripped_key[:10]}...' contains placeholder pattern '{placeholder}'."
                if is_prod:
                    raise RuntimeError(
                        f"Insecure placeholder API key detected in production: {msg} "
                        "Please configure a cryptographically random secret key."
                    )
                logger.warning(
                    f'⚠️ SECURITY WARNING: {msg} Generate a safe key using python -c "import secrets; print(secrets.token_urlsafe(32))".',
                    extra={"request_id": "startup"},
                )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup / shutdown lifecycle."""
    validate_startup_security()

    # Production guard: Refuse to run GEMINI_FAKE in production
    is_fake = settings.gemini_fake or os.getenv("GEMINI_FAKE", "").strip().lower() in ("1", "true", "yes")
    if settings.env.strip().lower() == "production" and is_fake:
        raise RuntimeError("GEMINI_FAKE test double is strictly forbidden when ENV=production.")

    await run_in_threadpool(verify_configured_model_availability)
    seed_result = seed_sample_data()
    if seed_result.get("seeded"):
        logger.info(
            "Seeded sample data (kb_files=%d, workspace_files=%d).",
            seed_result["knowledge_base_copied"],
            seed_result["workspace_copied"],
            extra={"request_id": "startup"},
        )

    startup_vector_index_check()

    try:
        purge_res = purge_expired_messages()
        if purge_res["messages_deleted"] or purge_res["sessions_deleted"]:
            logger.info(
                "Retention purge at startup removed %d message(s) and %d empty session(s).",
                purge_res["messages_deleted"],
                purge_res["sessions_deleted"],
                extra={"request_id": "startup"},
            )
    except Exception as exc:
        logger.warning("Startup chat retention purge skipped: %s", exc, extra={"request_id": "startup"})

    purge_stop_event = threading.Event()

    def _daily_retention_loop() -> None:
        while not purge_stop_event.wait(86400.0):
            try:
                res = purge_expired_messages()
                if res["messages_deleted"] or res["sessions_deleted"]:
                    logger.info(
                        "Daily retention purge removed %d message(s) and %d empty session(s).",
                        res["messages_deleted"],
                        res["sessions_deleted"],
                        extra={"request_id": "retention"},
                    )
            except Exception as exc:
                logger.warning("Daily chat retention purge error: %s", exc, extra={"request_id": "retention"})

    purge_thread = threading.Thread(target=_daily_retention_loop, name="chat-retention-purge", daemon=True)
    purge_thread.start()

    logger.info(
        "Enterprise AI Employee API starting – %d tools registered. (env=%s)",
        len(TOOLS),
        settings.env,
        extra={"request_id": "startup"},
    )
    try:
        yield
    finally:
        purge_stop_event.set()
        logger.info("Enterprise AI Employee API is shutting down.", extra={"request_id": "shutdown"})


is_production = settings.env.strip().lower() == "production"

app = FastAPI(
    title="Enterprise AI Employee API",
    version="0.5.0",
    lifespan=lifespan,
    docs_url=None if is_production else "/docs",
    redoc_url=None if is_production else "/redoc",
    openapi_url=None if is_production else "/openapi.json",
)


# --- Request-ID and Structured Logging Middleware --- #
@app.middleware("http")
async def request_id_and_logging_middleware(request: Request, call_next):
    raw_req_id = (request.headers.get("X-Request-ID") or "").strip()
    req_id = raw_req_id if REQUEST_ID_REGEX.fullmatch(raw_req_id) else uuid.uuid4().hex
    request.state.request_id = req_id
    start_time = time.time()

    try:
        response = await call_next(request)
    except Exception:
        duration_ms = round((time.time() - start_time) * 1000.0, 2)
        logger.exception(
            "Unhandled server exception during request [method=%s path=%s duration_ms=%s]",
            request.method,
            request.url.path,
            duration_ms,
            extra={"request_id": req_id},
        )
        return JSONResponse(
            status_code=500,
            content={"detail": f"An internal server error occurred. Request ID: {req_id}"},
            headers={
                "X-Request-ID": req_id,
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "strict-origin-when-cross-origin",
                "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
            },
        )

    duration_ms = round((time.time() - start_time) * 1000.0, 2)
    response.headers["X-Request-ID"] = req_id

    # Security Headers (Compliance Check 10.1 + strict 'self' CSP)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    if "Content-Security-Policy" not in response.headers and request.url.path not in ("/docs", "/redoc"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "font-src 'self'; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "frame-ancestors 'none'"
        )
    if request.url.path.startswith("/static/") and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-cache"

    # Safe structured access log - never log Authorization headers, keys, or message bodies
    logger.info(
        "HTTP %s %s -> %d (%s ms)",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
        extra={"request_id": req_id},
    )
    return response


# --- CORS Middleware Configuration --- #
raw_origins = settings.allowed_origins.strip()
origins = [o.strip() for o in raw_origins.split(",") if o.strip()] if raw_origins else []
if not origins:
    origins = ["http://localhost:8000", "http://127.0.0.1:8000"]

# Never combine "*" with allow_credentials=True
if "*" in origins:
    allow_credentials = False
else:
    allow_credentials = True

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files (static files are open / exempt from API key auth)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Include routers protected with API-key authentication
app.include_router(chat_router, dependencies=[Depends(verify_api_key)])
app.include_router(knowledge_base_router, dependencies=[Depends(verify_api_key)])
app.include_router(analytics_router, dependencies=[Depends(verify_api_key)])
app.include_router(workflows_router, dependencies=[Depends(verify_api_key)])
app.include_router(privacy_router, dependencies=[Depends(verify_api_key)])
app.include_router(usage_router, dependencies=[Depends(verify_api_key)])


@app.get("/")
async def home(request: Request):
    """
    Root endpoint: serves dashboard for browsers, requires auth for JSON API clients.
    """
    accept = request.headers.get("accept", "").lower()
    if "text/html" in accept:
        return FileResponse(str(STATIC_DIR / "index.html"), headers={"Cache-Control": "no-cache"})

    # For API clients asking for JSON, verify auth
    await verify_api_key(request, request.headers.get("Authorization"))

    return {
        "status": "online",
        "service": "Enterprise AI Employee",
        "version": app.version,
        "dashboard": "/dashboard",
        "knowledge_base": "/knowledge-base/stats",
        "analytics": "/analytics/reports",
        "workflows": "/workflows/tasks",
        "total_tools": len(TOOLS),
        "available_tools": [tool.__name__ for tool in TOOLS],
    }


@app.get("/health")
def health_check():
    """Health check endpoint for Docker / load-balancer probes and monitoring (auth exempt)."""
    has_real_key = is_configured_gemini_key(settings.gemini_api_key or os.getenv("GEMINI_API_KEY", ""))
    is_fake = settings.gemini_fake or os.getenv("GEMINI_FAKE", "").strip().lower() in ("1", "true", "yes")
    try:
        has_db_keys = has_active_db_keys()
    except Exception:
        has_db_keys = False
    auth_required = bool(settings.all_api_keys) or has_db_keys
    return {
        "status": "healthy",
        "version": app.version,
        "gemini_configured": has_real_key,
        "gemini_fake": is_fake,
        "auth_required": auth_required,
    }


@app.get("/auth/status", dependencies=[Depends(verify_api_key), Depends(rate_limiter)])
def auth_status(request: Request):
    """Return authenticated caller metadata (model, admin flag, runtime env) safely under auth + rate limiting."""
    try:
        has_db_keys = has_active_db_keys()
    except Exception:
        has_db_keys = False
    return {
        "authenticated": True,
        "is_admin": is_admin_request(request),
        "model": settings.gemini_model,
        "env": settings.env.strip().lower(),
        "auth_required": bool(settings.all_api_keys) or has_db_keys,
    }


@app.get("/dashboard")
def dashboard():
    """Serves static dashboard HTML (auth exempt, frontend prompts for API key)."""
    return FileResponse(str(STATIC_DIR / "index.html"), headers={"Cache-Control": "no-cache"})


@app.get("/.well-known/security.txt", include_in_schema=False)
def security_txt():
    """Security contact disclosure per RFC 9116. Returns 404 when SECURITY_CONTACT is unset."""
    raw_contact = (settings.security_contact or os.getenv("SECURITY_CONTACT", "")).strip()
    if not raw_contact:
        raise HTTPException(status_code=404, detail="security.txt not configured")

    if "://" not in raw_contact and not raw_contact.lower().startswith(("mailto:", "tel:")) and "@" in raw_contact:
        contact_line = f"mailto:{raw_contact}"
    else:
        contact_line = raw_contact

    content = (
        f"Contact: {contact_line}\n"
        "Expires: 2027-12-31T23:59:59.000Z\n"
        "Preferred-Languages: en\n"
        "Policy: Please report security vulnerabilities responsibly.\n"
    )
    return PlainTextResponse(content, media_type="text/plain")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=settings.debug)
