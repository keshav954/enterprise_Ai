"""
Config parity tests for Task 5:
- Every Settings environment variable alias must be documented in .env.example
- API_AUTH_TOKEN is clearly marked deprecated in .env.example and emits a warning log when set
"""
import logging
import re
from pathlib import Path

from pydantic import AliasChoices

from app.config.settings import Settings, _warned_legacy_tokens


def _env_vars_in_settings() -> set[str]:
    env_vars: set[str] = set()
    for field_name, field_info in Settings.model_fields.items():
        alias = field_info.validation_alias
        if isinstance(alias, AliasChoices):
            # Primary canonical name is the first choice
            env_vars.add(str(alias.choices[0]))
        elif isinstance(alias, str) and alias.strip():
            env_vars.add(alias.strip())
        else:
            env_vars.add(field_name.upper())
    return env_vars


def _env_vars_in_example() -> tuple[set[str], str]:
    text = Path(".env.example").read_text(encoding="utf-8")
    keys = set(re.findall(r"(?m)^\s*([A-Z][A-Z0-9_]*)\s*=", text))
    return keys, text


def test_every_settings_env_var_is_documented_in_env_example():
    defined_in_settings = _env_vars_in_settings()
    documented_in_example, _ = _env_vars_in_example()

    missing = sorted(defined_in_settings - documented_in_example)
    assert not missing, f"Settings missing from .env.example: {missing}"


def test_host_port_debug_and_deprecated_api_auth_token_documented_and_warned(caplog):
    documented, raw_text = _env_vars_in_example()
    for required_var in ("HOST", "PORT", "DEBUG", "API_AUTH_TOKEN", "WORKSPACE_MAX_FILES", "WORKSPACE_MAX_TOTAL_MB"):
        assert required_var in documented

    # Must clearly mark API_AUTH_TOKEN as deprecated in .env.example
    assert "DEPRECATED" in raw_text
    assert "API_AUTH_TOKEN" in raw_text

    # Setting API_AUTH_TOKEN logs a clear deprecation warning even if APP_API_KEY is also present
    token = "deprecated-parity-token-123456"
    _warned_legacy_tokens.discard(token)
    with caplog.at_level(logging.WARNING, logger="app.config.settings"):
        s = Settings(_env_file=None, APP_API_KEY="primary-key-1234567890", API_AUTH_TOKEN=token)
        _ = s.api_keys
    assert any("API_AUTH_TOKEN" in rec.message and "deprecated" in rec.message.lower() for rec in caplog.records)
