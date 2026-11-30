"""Authentication (JWT via Auth0 / Azure AD JWKS or HS256 secret; `none` for local dev), plan quotas, audit log."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import AuditLog, Report, User


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True)


def decode_token(token: str) -> dict[str, Any]:
    s = get_settings()
    options = {"verify_aud": bool(s.jwt_audience), "verify_iss": bool(s.jwt_issuer)}
    kwargs: dict[str, Any] = {"options": options}
    if s.jwt_audience:
        kwargs["audience"] = s.jwt_audience
    if s.jwt_issuer:
        kwargs["issuer"] = s.jwt_issuer
    try:
        if s.jwt_jwks_url:
            key = _jwks_client(s.jwt_jwks_url).get_signing_key_from_jwt(token).key
            return jwt.decode(token, key, algorithms=["RS256", "ES256"], **kwargs)
        if s.jwt_secret:
            return jwt.decode(token, s.jwt_secret, algorithms=["HS256"], **kwargs)
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {exc}") from exc
    raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "JWT auth enabled but no JWKS URL or secret configured")


def issue_dev_token(email: str, hours: int = 12) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    claims: dict[str, Any] = {"sub": email, "email": email, "iat": now, "exp": now + timedelta(hours=hours)}
    if s.jwt_audience:
        claims["aud"] = s.jwt_audience
    if s.jwt_issuer:
        claims["iss"] = s.jwt_issuer
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def _get_or_create(db: Session, email: str, external_id: str | None) -> User:
    user = None
    if external_id:
        user = db.query(User).filter(User.external_id == external_id).first()
    if user is None:
        user = db.query(User).filter(User.email == email).first()
    if user is None:
        user = User(email=email, external_id=external_id, subscription_type=get_settings().default_plan)
        db.add(user)
        db.commit()
    return user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    s = get_settings()
    if s.auth_mode == "none":
        return _get_or_create(db, s.dev_user_email, None)
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token",
                            headers={"WWW-Authenticate": "Bearer"})
    claims = decode_token(header.split(" ", 1)[1].strip())
    email = claims.get("email") or claims.get("preferred_username") or claims.get("upn") or claims.get("sub")
    if not email:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token has no subject")
    return _get_or_create(db, email, claims.get("sub"))


def enforce_report_quota(db: Session, user: User) -> None:
    limit = get_settings().plan_report_limits.get(user.subscription_type, 0)
    if not limit:
        return
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = db.query(func.count(Report.id)).filter(Report.user_id == user.id, Report.generated_at >= start).scalar()
    if used >= limit:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED,
                            f"The {user.subscription_type} plan allows {limit} reports per month. Upgrade to Pro.")


def audit(db: Session, user: User | None, action: str, resource_id: str | None = None,
          details: dict[str, Any] | None = None) -> None:
    db.add(AuditLog(user_id=user.id if user else None, action=action, resource_id=resource_id, details=details))
    db.commit()
