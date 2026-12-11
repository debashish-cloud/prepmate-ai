"""
Lightweight HMAC-SHA256 Session Authentication for PrepMate AI (Day 108 / MVP-03).
"""

import os
import hmac
import hashlib
from typing import Optional
from fastapi import Header, HTTPException

AUTH_SECRET = os.getenv("AUTH_SECRET", "dev-secret-change-in-production")


def create_session_token(user_id: str) -> str:
    """Create a signed token `<user_id>.<hmac_signature>`."""
    sig = hmac.new(
        AUTH_SECRET.encode("utf-8"),
        user_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{user_id}.{sig}"


def verify_session_token(token: str) -> Optional[str]:
    """Verify HMAC signature and return user_id, or None if invalid/tampered."""
    if "." not in token:
        return None
    user_id, provided_sig = token.rsplit(".", 1)
    if not user_id:
        return None
    expected_sig = hmac.new(
        AUTH_SECRET.encode("utf-8"),
        user_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if hmac.compare_digest(provided_sig, expected_sig):
        return user_id
    return None


async def get_current_user(authorization: Optional[str] = Header(default=None)) -> str:
    """FastAPI dependency extracting and verifying `Authorization: Bearer <token>`."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid Authorization header. Expected: Bearer <token>",
        )
    token = authorization.removeprefix("Bearer ").strip()
    user_id = verify_session_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid or tampered session token.")
    return user_id
