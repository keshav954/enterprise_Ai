import re
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.config.settings import settings

SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}\Z"
SESSION_ID_REGEX = re.compile(SESSION_ID_PATTERN)


class ChatRequest(BaseModel):
    message: str = Field(..., description="User message text (1 to MAX_MESSAGE_CHARS characters)")
    session_id: Optional[str] = Field(
        None,
        description="Optional session ID matching ^[A-Za-z0-9_-]{8,64}$",
    )

    @field_validator("message")
    @classmethod
    def validate_message(cls, v: str) -> str:
        max_chars = max(1, int(settings.max_message_chars or 1))
        if not v or len(v.strip()) == 0:
            raise ValueError(f"Message must be between 1 and {max_chars} characters and cannot be empty.")
        if len(v) > max_chars:
            raise ValueError(f"Message exceeds maximum allowed length of {max_chars} characters.")
        return v

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            if not SESSION_ID_REGEX.fullmatch(v):
                raise ValueError("session_id must match ^[A-Za-z0-9_-]{8,64}$")
        return v
