"""
Sign In, Sign Up & Logout endpoints for the Enterprise AI Employee User Portal.
"""
from __future__ import annotations

import hashlib
import re
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.config.settings import settings
from app.memory import memory_service
from app.security.guard import (
    consume_auth_failure_limit,
    heavy_rate_limiter,
    rate_limiter,
    verify_api_key,
)
from app.services.user_excel_service import record_user_usage

router = APIRouter(prefix="/auth", tags=["Auth Portal"])

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+\Z")


class SignUpRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("full_name", mode="before")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = " ".join(str(value or "").split())
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        cleaned = str(value or "").strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Please enter a valid email address.")
        return cleaned


class SignInRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return str(value or "").strip().lower()


def _public_user_payload(user_dict: dict) -> dict:
    return {
        "id": int(user_dict["id"]),
        "full_name": user_dict["full_name"],
        "email": user_dict["email"],
        "is_admin": bool(user_dict.get("is_admin", False)),
    }


@router.post("/signup", status_code=201, dependencies=[Depends(heavy_rate_limiter)])
def portal_signup(payload: SignUpRequest):
    """Register a new portal user account and issue a scoped bearer session token."""
    if not settings.allow_public_signup:
        raise HTTPException(
            status_code=403,
            detail="Public sign-up is disabled on this server. Ask an administrator for an API key.",
        )

    try:
        created = memory_service.create_user_account(
            full_name=payload.full_name,
            email=payload.email,
            password=payload.password,
        )
    except ValueError as exc:
        if str(exc) == "email_exists":
            raise HTTPException(
                status_code=409,
                detail="An account with this email already exists. Please sign in instead.",
            ) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    user = created["user"]
    record_user_usage(
        key_hash=user["tenant_hash"],
        key_id=f"user:{user['id']}",
        key_name=f"{user['full_name']} ({user['email']})",
        is_admin=False,
        method="POST",
        endpoint="/auth/signup",
        data_summary=f"Signed up via portal ({user['email']})",
    )
    return {
        "access_token": created["access_token"],
        "token_type": "bearer",
        "user": _public_user_payload(user),
    }


@router.post("/signin", dependencies=[Depends(rate_limiter)])
def portal_signin(payload: SignInRequest, request: Request):
    """Authenticate an existing portal user by email/password and issue a bearer session token."""
    auth_result = memory_service.authenticate_user_account(
        email=payload.email,
        password=payload.password,
    )
    if auth_result is None:
        consume_auth_failure_limit(request)
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = auth_result["user"]
    record_user_usage(
        key_hash=user["tenant_hash"],
        key_id=f"user:{user['id']}",
        key_name=f"{user['full_name']} ({user['email']})",
        is_admin=bool(user.get("is_admin", False)),
        method="POST",
        endpoint="/auth/signin",
        data_summary=f"Signed in via portal ({user['email']})",
    )
    return {
        "access_token": auth_result["access_token"],
        "token_type": "bearer",
        "user": _public_user_payload(user),
    }


@router.post("/logout", dependencies=[Depends(verify_api_key)])
def portal_logout(authorization: Optional[str] = Header(None, alias="Authorization")):
    """Revoke the active portal bearer session token cleanly."""
    revoked = False
    if authorization and len(authorization) >= 7 and authorization[:7].lower() == "bearer ":
        raw_token = authorization[7:].strip()
        if raw_token:
            token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            revoked = memory_service.revoke_user_session_by_hash(token_hash)
    return {"signed_out": True, "token_revoked": revoked}
