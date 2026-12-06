"""
Observability utilities: single-line JSON structured logging formatter
and thread-safe Prometheus-format request & session metrics.
"""
import json
import logging
import re
import threading
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, Tuple

_SECRET_PATTERN = re.compile(r"(Bearer\s+[A-Za-z0-9._~+/-]+=*|eai_[A-Za-z0-9_-]{8,})", re.IGNORECASE)

_metrics_lock = threading.Lock()
_request_counts: Dict[Tuple[str, str, str], int] = defaultdict(int)
_error_counts: Dict[Tuple[str, str, str], int] = defaultdict(int)
_duration_seconds_sum: Dict[Tuple[str, str], float] = defaultdict(float)
_duration_seconds_count: Dict[Tuple[str, str], int] = defaultdict(int)


def redact_secrets(text: str) -> str:
    """Scrub accidental Bearer tokens or managed API key secrets from log messages."""
    if not text:
        return ""
    return _SECRET_PATTERN.sub("[REDACTED]", text)


class RequestIdFilter(logging.Filter):
    """Ensure every log record carries request_id and masked key_id attributes."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = "-"
        if not hasattr(record, "key_id"):
            record.key_id = "-"
        return True


class JsonLogFormatter(logging.Formatter):
    """Format every log record as one valid JSON line without leaking raw secrets."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": str(getattr(record, "request_id", "-") or "-"),
            "key_id": str(getattr(record, "key_id", "-") or "-"),
            "method": getattr(record, "method", None),
            "route": str(getattr(record, "route", "-") or "-"),
            "status": getattr(record, "status", None),
            "duration_ms": getattr(record, "duration_ms", None),
            "message": redact_secrets(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def record_request_metric(method: str, route: str, status_code: int, duration_ms: float) -> None:
    """Record HTTP request counts, 4xx/5xx error counts, and latency safely across threads."""
    clean_method = str(method or "GET").upper()
    clean_route = str(route or "/unknown")
    clean_status = str(int(status_code))
    dur_s = max(0.0, float(duration_ms) / 1000.0)

    with _metrics_lock:
        _request_counts[(clean_method, clean_route, clean_status)] += 1
        _duration_seconds_sum[(clean_method, clean_route)] += dur_s
        _duration_seconds_count[(clean_method, clean_route)] += 1
        if 400 <= int(status_code) < 500:
            _error_counts[(clean_method, clean_route, "4xx")] += 1
        elif int(status_code) >= 500:
            _error_counts[(clean_method, clean_route, "5xx")] += 1


def reset_metrics() -> None:
    """Clear collected metrics counters (intended for isolated tests)."""
    with _metrics_lock:
        _request_counts.clear()
        _error_counts.clear()
        _duration_seconds_sum.clear()
        _duration_seconds_count.clear()


def _escape_prom_label(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def render_prometheus_metrics(active_sessions: int) -> str:
    """Render in-memory HTTP and session metrics in Prometheus 0.0.4 text format."""
    lines = [
        "# HELP app_http_requests_total Total HTTP requests processed by route and status.",
        "# TYPE app_http_requests_total counter",
    ]
    with _metrics_lock:
        for (method, route, status), count in sorted(_request_counts.items()):
            lines.append(
                f'app_http_requests_total{{method="{_escape_prom_label(method)}",'
                f'route="{_escape_prom_label(route)}",status="{_escape_prom_label(status)}"}} {count}'
            )

        lines.extend(
            [
                "# HELP app_http_errors_total Total HTTP 4xx and 5xx error responses by route.",
                "# TYPE app_http_errors_total counter",
            ]
        )
        for (method, route, status_class), count in sorted(_error_counts.items()):
            lines.append(
                f'app_http_errors_total{{method="{_escape_prom_label(method)}",'
                f'route="{_escape_prom_label(route)}",status_class="{_escape_prom_label(status_class)}"}} {count}'
            )

        lines.extend(
            [
                "# HELP app_http_request_duration_seconds HTTP request duration summary in seconds.",
                "# TYPE app_http_request_duration_seconds summary",
            ]
        )
        for (method, route), total_s in sorted(_duration_seconds_sum.items()):
            count = _duration_seconds_count[(method, route)]
            lines.append(
                f'app_http_request_duration_seconds_sum{{method="{_escape_prom_label(method)}",'
                f'route="{_escape_prom_label(route)}"}} {total_s:.6f}'
            )
            lines.append(
                f'app_http_request_duration_seconds_count{{method="{_escape_prom_label(method)}",'
                f'route="{_escape_prom_label(route)}"}} {count}'
            )

    lines.extend(
        [
            "# HELP app_active_sessions Active in-memory Gemini chat sessions.",
            "# TYPE app_active_sessions gauge",
            f"app_active_sessions {int(active_sessions)}",
        ]
    )
    return "\n".join(lines) + "\n"
