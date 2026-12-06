"""
Enterprise AI Employee - Application Entrypoint
Run locally (binds to 127.0.0.1 by default):
    python run.py
Or explicitly expose on all interfaces (requires APP_API_KEY):
    python run.py --host 0.0.0.0 --port 8000
"""
import argparse
import ipaddress
import os
import secrets
import shutil
import sys
from pathlib import Path
from typing import Optional

import uvicorn


def is_loopback_host(host: str) -> bool:
    """Return True if host is a loopback address (127.0.0.1, localhost, ::1, etc.)."""
    normalized = (host or "").strip().lower()
    if normalized in ("127.0.0.1", "localhost", "::1"):
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def read_env_value(env_path: Path, key: str) -> str:
    """Read a key's value from a .env file without modifying environment state."""
    if not env_path.exists():
        return ""
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() != key:
            continue
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            return val[1:-1]
        if "#" in val:
            val = val.split("#", 1)[0].strip()
        return val.strip('"').strip("'")
    return ""


def write_env_value(env_path: Path, key: str, value: str, example_path: Optional[Path] = None) -> None:
    """Write or update a key=value entry inside a .env file."""
    if not env_path.exists() and example_path is not None and example_path.exists():
        shutil.copyfile(example_path, env_path)

    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    updated = False
    new_lines = []
    for raw_line in lines:
        stripped = raw_line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k, _ = stripped.split("=", 1)
            if k.strip() == key:
                new_lines.append(f"{key}={value}")
                updated = True
                continue
        new_lines.append(raw_line)

    if not updated:
        new_lines.append(f"{key}={value}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def has_configured_api_key(env_path: Path = Path(".env")) -> bool:
    """Return True if APP_API_KEY or API_AUTH_TOKEN is configured in env or .env."""
    if os.environ.get("APP_API_KEY", "").strip() or os.environ.get("API_AUTH_TOKEN", "").strip():
        return True
    if read_env_value(env_path, "APP_API_KEY") or read_env_value(env_path, "API_AUTH_TOKEN"):
        return True
    return False


def ensure_env_api_key(
    env_path: Path = Path(".env"),
    example_path: Optional[Path] = Path(".env.example"),
) -> Optional[str]:
    """
    If .env has no APP_API_KEY (and none is set in process env), generate one using
    secrets.token_urlsafe(32), write it to .env, print it once, and return it.
    Returns None if a key was already configured.
    """
    if not env_path.exists() and example_path is not None and example_path.exists():
        shutil.copyfile(example_path, env_path)

    if has_configured_api_key(env_path):
        return None

    generated_key = secrets.token_urlsafe(32)
    write_env_value(env_path, "APP_API_KEY", generated_key, example_path=example_path)
    os.environ["APP_API_KEY"] = generated_key

    print("=" * 60)
    print("  GENERATED NEW APP_API_KEY (saved to .env)")
    print(f"  APP_API_KEY={generated_key}")
    print("  Save this key now — you will need it to sign in to the dashboard.")
    print("=" * 60)
    return generated_key


def validate_bind_host(host: str, env_path: Path = Path(".env")) -> None:
    """Refuse to bind on a non-loopback host unless an API key is configured."""
    if not is_loopback_host(host) and not has_configured_api_key(env_path):
        raise RuntimeError(
            f"Refusing to bind to non-loopback host '{host}' without an API key configured. "
            "Set APP_API_KEY in .env or environment before exposing the server externally."
        )


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments. Defaults host to HOST env/.env (127.0.0.1 fallback) unless --host is passed."""
    env_path = Path(".env")
    # Honor explicit HOST in .env (guarded by validate_bind_host), while ignoring ambient HOST env vars
    default_host = read_env_value(env_path, "HOST") or "127.0.0.1"
    raw_port = os.getenv("PORT") or read_env_value(env_path, "PORT") or "8000"
    try:
        default_port = int(raw_port)
    except ValueError:
        default_port = 8000
    default_debug = (os.getenv("DEBUG") or read_env_value(env_path, "DEBUG")).lower() in ("1", "true", "yes")

    parser = argparse.ArgumentParser(
        description="Enterprise AI Employee Server",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--host",
        default=default_host,
        help="Network interface to bind to (pass --host 0.0.0.0 explicitly to expose externally)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=default_port,
        help="Port to listen on",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        default=default_debug,
        help="Enable auto-reload on code changes (development)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Number of worker processes. Enforced at 1 while sessions and rate limits are in-memory.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None):
    args = parse_args(argv)
    env_path = Path(".env")
    example_path = Path(".env.example")

    if args.workers > 1:
        print(
            f"[WARNING] --workers {args.workers} requested, but in-memory sessions/rate-limits require a single worker. Using 1 worker.",
            file=sys.stderr,
        )

    # Refuse non-loopback bind if no API key is configured
    try:
        validate_bind_host(args.host, env_path=env_path)
    except RuntimeError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    # On safe loopback startup, auto-generate APP_API_KEY if .env has none
    ensure_env_api_key(env_path=env_path, example_path=example_path)

    # Import settings after .env is prepared so Settings reads the newly generated key
    from app.config.settings import is_configured_gemini_key, settings

    gemini_ready = is_configured_gemini_key(settings.gemini_api_key or os.getenv("GEMINI_API_KEY", ""))

    print("=" * 60)
    print("  Enterprise AI Employee API & Dashboard")
    print(f"  URL: http://{args.host}:{args.port}")
    print(f"  Dashboard: http://{args.host}:{args.port}/dashboard")
    print(f"  Model: {settings.gemini_model}")
    print(f"  Gemini Configured: {'Yes' if gemini_ready else 'No (set GEMINI_API_KEY in .env)'}")
    print("=" * 60)

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        workers=1,
        proxy_headers=True,
    )


if __name__ == "__main__":
    main()
