import logging
import tomllib
from pathlib import Path
from typing import List

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)
_warned_legacy_tokens: set[str] = set()
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def get_app_version() -> str:
    """Read the canonical application version from pyproject.toml."""
    pyproject_path = PROJECT_ROOT / "pyproject.toml"
    try:
        with pyproject_path.open("rb") as f:
            data = tomllib.load(f)
        version = str(data.get("project", {}).get("version", "")).strip()
        if version:
            return version
    except Exception:
        pass
    return "0.5.0"


APP_VERSION = get_app_version()

# Single source of truth for default LLM model and fallback chain
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_GEMINI_FALLBACK_MODELS = "gemini-3.5-flash-lite"
_GEMINI_PLACEHOLDER_PREFIXES = ("your_", "replace_", "put_your_", "example")


def is_configured_gemini_key(api_key: str) -> bool:
    """Return True only if api_key is non-empty and not an example placeholder."""
    cleaned = (api_key or "").strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    if lowered in {"your_gemini_api_key_here", "your-api-key", "changeme", "none", "null"}:
        return False
    return not any(lowered.startswith(prefix) for prefix in _GEMINI_PLACEHOLDER_PREFIXES)


class Settings(BaseSettings):
    gemini_api_key: str = Field(default="", validation_alias="GEMINI_API_KEY")
    gemini_model: str = Field(default=DEFAULT_GEMINI_MODEL, validation_alias="GEMINI_MODEL")
    gemini_fallback_models: str = Field(
        default=DEFAULT_GEMINI_FALLBACK_MODELS,
        validation_alias="GEMINI_FALLBACK_MODELS",
    )
    gemini_fake: bool = Field(default=False, validation_alias="GEMINI_FAKE")
    max_sessions: int = Field(default=100, validation_alias="MAX_SESSIONS")

    # Deployment settings
    host: str = Field(default="127.0.0.1", validation_alias="HOST")
    port: int = Field(default=8000, validation_alias="PORT")
    debug: bool = Field(default=False, validation_alias="DEBUG")
    env: str = Field(default="development", validation_alias="ENV")

    # Security, Auth & CORS
    app_api_key: str = Field(default="", validation_alias="APP_API_KEY")
    app_admin_keys: str = Field(default="", validation_alias="APP_ADMIN_KEYS")
    api_auth_token: str = Field(default="", validation_alias="API_AUTH_TOKEN")
    allow_public_signup: bool = Field(default=True, validation_alias="ALLOW_PUBLIC_SIGNUP")
    allowed_origins: str = Field(
        default="http://localhost:8000,http://127.0.0.1:8000",
        validation_alias="ALLOWED_ORIGINS",
    )
    rate_limit_per_min: int = Field(
        default=30,
        validation_alias=AliasChoices("RATE_LIMIT_PER_MIN", "RATE_LIMIT_PER_MINUTE"),
    )
    rate_limit_heavy_per_min: int = Field(
        default=5,
        validation_alias=AliasChoices("RATE_LIMIT_HEAVY_PER_MIN"),
    )
    default_daily_requests: int = Field(default=1000, validation_alias="DEFAULT_DAILY_REQUESTS")
    workspace_max_files: int = Field(default=200, validation_alias="WORKSPACE_MAX_FILES")
    workspace_max_total_mb: int = Field(default=100, validation_alias="WORKSPACE_MAX_TOTAL_MB")
    max_message_chars: int = Field(default=4000, validation_alias="MAX_MESSAGE_CHARS")
    security_contact: str = Field(default="", validation_alias="SECURITY_CONTACT")
    seed_sample_data: bool = Field(default=False, validation_alias="SEED_SAMPLE_DATA")
    kb_max_distance: float = Field(default=0.85, validation_alias="KB_MAX_DISTANCE")

    # Database & Retention
    memory_db_path: str = Field(default="data/memory.db", validation_alias="MEMORY_DB_PATH")
    users_excel_path: str = Field(default="data/users_activity.xlsx", validation_alias="USERS_EXCEL_PATH")
    chat_retention_days: int = Field(default=90, validation_alias="CHAT_RETENTION_DAYS")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("gemini_model", mode="before")
    @classmethod
    def _clean_gemini_model(cls, v):
        if v is None or not str(v).strip():
            return DEFAULT_GEMINI_MODEL
        return str(v).strip()

    @field_validator("env", mode="before")
    @classmethod
    def _clean_env(cls, v):
        if v is None or not str(v).strip():
            return "development"
        return str(v).strip()

    @field_validator("memory_db_path", mode="before")
    @classmethod
    def _clean_memory_db_path(cls, v):
        if v is None or not str(v).strip():
            return "data/memory.db"
        return str(v).strip()

    @field_validator("users_excel_path", mode="before")
    @classmethod
    def _clean_users_excel_path(cls, v):
        if v is None or not str(v).strip():
            return "data/users_activity.xlsx"
        return str(v).strip()

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _clean_allowed_origins(cls, v):
        if v is None:
            return ""
        return str(v).strip()

    @field_validator("gemini_fake", "debug", "seed_sample_data", mode="before")
    @classmethod
    def _blank_bool_default(cls, v, info):
        if isinstance(v, str) and not v.strip():
            return cls.model_fields[info.field_name].default
        return v

    @field_validator("max_sessions", "port", "rate_limit_per_min", "rate_limit_heavy_per_min", "default_daily_requests", "workspace_max_files", "workspace_max_total_mb", "max_message_chars", "chat_retention_days", mode="before")
    @classmethod
    def _blank_int_default(cls, v, info):
        if isinstance(v, str) and not v.strip():
            return cls.model_fields[info.field_name].default
        return v

    @field_validator("workspace_max_files", "workspace_max_total_mb")
    @classmethod
    def _clamp_workspace_quotas(cls, v: int) -> int:
        return max(1, int(v))

    @field_validator("default_daily_requests")
    @classmethod
    def _clamp_default_daily_requests(cls, v: int) -> int:
        return max(0, int(v))

    @field_validator("chat_retention_days")
    @classmethod
    def _clamp_retention_days(cls, v: int) -> int:
        return max(0, int(v))

    @field_validator("kb_max_distance", mode="before")
    @classmethod
    def _blank_float_default(cls, v):
        if isinstance(v, str) and not v.strip():
            return 0.85
        return v

    @field_validator("max_message_chars")
    @classmethod
    def _clamp_max_message_chars(cls, v: int) -> int:
        return max(1, int(v))

    @property
    def api_keys(self) -> List[str]:
        """Returns parsed list of valid API keys from APP_API_KEY or deprecated API_AUTH_TOKEN."""
        app_key = (self.app_api_key or "").strip()
        legacy_key = (self.api_auth_token or "").strip()
        if legacy_key and legacy_key not in _warned_legacy_tokens:
            _warned_legacy_tokens.add(legacy_key)
            logger.warning(
                "DEPRECATION WARNING: 'API_AUTH_TOKEN' is deprecated and will be removed in a future release. "
                "Please migrate to 'APP_API_KEY'."
            )
        raw = app_key or legacy_key
        if not raw:
            return []
        return [k.strip() for k in raw.split(",") if k.strip()]

    @property
    def admin_keys(self) -> List[str]:
        """Returns parsed list of admin API keys from APP_ADMIN_KEYS, or defaults to first key in api_keys."""
        raw = self.app_admin_keys.strip()
        if raw:
            return [k.strip() for k in raw.split(",") if k.strip()]
        keys = self.api_keys
        if keys:
            return [keys[0]]
        return []

    @property
    def all_api_keys(self) -> List[str]:
        """Returns deduplicated list of all accepted API keys (api_keys + admin_keys)."""
        combined = list(self.api_keys)
        for ak in self.admin_keys:
            if ak not in combined:
                combined.append(ak)
        return combined

    @property
    def fallback_models(self) -> List[str]:
        """Returns parsed list of fallback models from GEMINI_FALLBACK_MODELS."""
        raw = self.gemini_fallback_models.strip()
        if not raw:
            return []
        return [m.strip() for m in raw.split(",") if m.strip()]

    @property
    def rate_limit_per_minute(self) -> int:
        """Backward-compatible alias for rate_limit_per_min."""
        return self.rate_limit_per_min

    @rate_limit_per_minute.setter
    def rate_limit_per_minute(self, value: int):
        self.rate_limit_per_min = value

    @property
    def effective_rate_limit(self) -> int:
        """Returns configured requests per minute limit (0 disables rate limiting)."""
        if self.rate_limit_per_min is None:
            return 30
        return max(0, int(self.rate_limit_per_min))

    @property
    def effective_heavy_rate_limit(self) -> int:
        """Returns configured heavy requests per minute limit (0 disables heavy limit)."""
        if self.rate_limit_heavy_per_min is None:
            return 5
        return max(0, int(self.rate_limit_heavy_per_min))


settings = Settings()
