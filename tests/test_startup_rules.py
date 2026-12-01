"""
Tests for Task 3: Safe API Key and Environment Startup Rules.
"""
import pytest

from app.config.settings import Settings
from app.main import validate_startup_security


def test_production_refuses_empty_key():
    """In production, missing or empty API key must raise RuntimeError."""
    s = Settings(ENV="production", APP_API_KEY="", GEMINI_API_KEY="")
    with pytest.raises(RuntimeError, match="Production mode requires APP_API_KEY"):
        validate_startup_security(s)


def test_production_refuses_non_development_open_access():
    """In non-development environments (e.g. staging), open access must be rejected."""
    s = Settings(ENV="staging", APP_API_KEY="", GEMINI_API_KEY="")
    with pytest.raises(RuntimeError, match="Open access .* is forbidden in 'staging' mode"):
        validate_startup_security(s)


def test_production_refuses_short_key():
    """In production, API keys shorter than 24 characters must raise RuntimeError."""
    s = Settings(ENV="production", APP_API_KEY="short-secret-key-1234", GEMINI_API_KEY="")
    assert len("short-secret-key-1234") < 24
    with pytest.raises(RuntimeError, match="Production API key must be at least 24 characters long"):
        validate_startup_security(s)


def test_production_refuses_placeholders():
    """In production, keys containing placeholder patterns must raise RuntimeError."""
    placeholders = [
        "your_api_key_here_12345678901234",
        "please_change_me_before_production_now",
        "an_example_api_key_that_is_long_enough",
        "super_secret_api_key_value_1234567890",
    ]
    for ph in placeholders:
        s = Settings(ENV="production", APP_API_KEY=ph, GEMINI_API_KEY="")
        with pytest.raises(RuntimeError, match="Insecure placeholder API key detected in production"):
            validate_startup_security(s)


def test_production_accepts_strong_key():
    """In production, a 24+ character non-placeholder key must pass validation cleanly."""
    valid_key = "k8Z_9pL2xVw7bNm4qR1sT3uY6cE0wA5jD"
    assert len(valid_key) >= 24
    s = Settings(ENV="production", APP_API_KEY=valid_key, GEMINI_API_KEY="")
    # Should not raise
    validate_startup_security(s)


def test_development_logs_warning_for_open_access(caplog):
    """In development, open access is permitted but logs a loud warning."""
    import logging
    s = Settings(ENV="development", APP_API_KEY="", GEMINI_API_KEY="")
    with caplog.at_level(logging.WARNING):
        validate_startup_security(s)
    assert any("running with open access" in record.message for record in caplog.records)


def test_development_logs_warning_for_insecure_keys(caplog):
    """In development, placeholder or short keys log warnings without raising exceptions."""
    import logging
    s = Settings(ENV="development", APP_API_KEY="your_secret_api_key_here", GEMINI_API_KEY="")
    with caplog.at_level(logging.WARNING):
        validate_startup_security(s)
    assert any("placeholder pattern" in record.message for record in caplog.records)


def test_ensure_env_api_key_generates_and_prints_once(tmp_path, monkeypatch, capsys):
    """If .env has no APP_API_KEY, generate one with token_urlsafe(32), write it, and print once."""
    import run

    monkeypatch.delenv("APP_API_KEY", raising=False)
    monkeypatch.delenv("API_AUTH_TOKEN", raising=False)

    env_file = tmp_path / ".env"
    example_file = tmp_path / ".env.example"
    example_file.write_text("GEMINI_API_KEY=\nAPP_API_KEY=\n", encoding="utf-8")

    generated = run.ensure_env_api_key(env_path=env_file, example_path=example_file)
    assert generated is not None
    assert len(generated) >= 32
    assert f"APP_API_KEY={generated}" in env_file.read_text(encoding="utf-8")

    out_first = capsys.readouterr().out
    assert generated in out_first
    assert "GENERATED NEW APP_API_KEY" in out_first

    # Second run must not regenerate or print again
    monkeypatch.delenv("APP_API_KEY", raising=False)
    second = run.ensure_env_api_key(env_path=env_file, example_path=example_file)
    assert second is None
    out_second = capsys.readouterr().out
    assert out_second == ""


def test_run_defaults_to_loopback_and_refuses_non_loopback_without_key(tmp_path, monkeypatch):
    """run.py binds to 127.0.0.1 by default and refuses non-loopback without a configured key."""
    import run

    monkeypatch.setenv("HOST", "0.0.0.0")
    args_default = run.parse_args([])
    assert args_default.host == "127.0.0.1"

    args_explicit = run.parse_args(["--host", "0.0.0.0"])
    assert args_explicit.host == "0.0.0.0"

    assert run.is_loopback_host("127.0.0.1") is True
    assert run.is_loopback_host("localhost") is True
    assert run.is_loopback_host("::1") is True
    assert run.is_loopback_host("0.0.0.0") is False

    monkeypatch.delenv("APP_API_KEY", raising=False)
    monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
    empty_env = tmp_path / ".env"
    empty_env.write_text("APP_API_KEY=\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="Refusing to bind to non-loopback host"):
        run.validate_bind_host("0.0.0.0", env_path=empty_env)

    # With a configured key in .env, non-loopback bind is allowed
    empty_env.write_text("APP_API_KEY=valid-non-loopback-key-1234567890\n", encoding="utf-8")
    run.validate_bind_host("0.0.0.0", env_path=empty_env)


def test_launchers_bind_loopback_by_default():
    """start.sh and start.bat must not hardcode --host 0.0.0.0 and must ensure APP_API_KEY."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    start_sh = (root / "start.sh").read_text(encoding="utf-8")
    start_bat = (root / "start.bat").read_text(encoding="utf-8")

    assert "--host 0.0.0.0" not in start_sh
    assert "--host 0.0.0.0" not in start_bat
    assert "ensure_env_api_key" in start_sh
    assert "ensure_env_api_key" in start_bat
