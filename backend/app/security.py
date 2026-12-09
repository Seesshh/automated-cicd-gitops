"""Request authentication helpers."""

from __future__ import annotations

import hashlib
import hmac

from fastapi import Depends, Header, HTTPException, status

from app.config import Settings, get_settings


def verify_github_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    """Check GitHub's X-Hub-Signature-256 header (HMAC-SHA256 of the raw body)."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def bearer_matches(expected: str, authorization: str | None) -> bool:
    if not expected or not authorization or not authorization.lower().startswith("bearer "):
        return False
    return hmac.compare_digest(authorization[7:].strip(), expected)


def require_admin(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    """Mutating endpoints are open while ADMIN_TOKEN is empty (local use) and
    require `Authorization: Bearer <ADMIN_TOKEN>` once it is set."""
    if not settings.admin_token:
        return
    if not bearer_matches(settings.admin_token, authorization):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This action needs the admin token (Authorization: Bearer <ADMIN_TOKEN>).",
            headers={"WWW-Authenticate": "Bearer"},
        )
