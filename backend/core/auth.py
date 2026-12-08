"""JWT authentication, bcrypt password hashing, role checks, and demo account seeding."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.database import UserModel, get_db
from backend.core.schemas import RoleType

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt(rounds=10)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def create_token(user: UserModel, token_type: str, expires_delta: timedelta) -> str:
    """Create a signed JWT access or refresh token."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str, expected_type: str = "access") -> dict:
    """Decode and validate a JWT token."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        ) from exc

    if payload.get("type") != expected_type:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Expected {expected_type} token.",
        )
    return payload


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> UserModel:
    """FastAPI dependency returning the authenticated active user."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    payload = decode_token(credentials.credentials, expected_type="access")
    user_id = int(payload["sub"])
    user = db.get(UserModel, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or disabled.",
        )
    return user


def require_roles(*allowed_roles: RoleType) -> Callable[[UserModel], UserModel]:
    """Role-based access control dependency."""

    def _checker(user: UserModel = Depends(get_current_user)) -> UserModel:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted for this action.",
            )
        return user

    return _checker


def ensure_demo_users(db: Session) -> None:
    """Seed demo operator & admin accounts configured in .env if missing."""
    settings = get_settings()
    demo_accounts = [
        {
            "email": settings.demo_operator_email.strip().lower(),
            "full_name": settings.demo_operator_name.strip(),
            "password": settings.demo_operator_password,
            "role": "operator",
        },
        {
            "email": settings.demo_compute_sre_email.strip().lower(),
            "full_name": settings.demo_compute_sre_name.strip(),
            "password": settings.demo_compute_sre_password,
            "role": "compute_sre",
        },
        {
            "email": settings.demo_facilities_ops_email.strip().lower(),
            "full_name": settings.demo_facilities_ops_name.strip(),
            "password": settings.demo_facilities_ops_password,
            "role": "facilities_ops",
        },
        {
            "email": settings.demo_admin_email.strip().lower(),
            "full_name": settings.demo_admin_name.strip(),
            "password": settings.demo_admin_password,
            "role": "admin",
        },
        {
            "email": settings.demo_finance_email.strip().lower(),
            "full_name": settings.demo_finance_name.strip(),
            "password": settings.demo_finance_password,
            "role": "finance",
        },
    ]
    changed = False
    for acc in demo_accounts:
        existing = db.query(UserModel).filter(UserModel.email == acc["email"]).first()
        if existing is None:
            db.add(
                UserModel(
                    email=acc["email"],
                    full_name=acc["full_name"],
                    password_hash=hash_password(acc["password"]),
                    role=acc["role"],
                    is_active=True,
                )
            )
            changed = True
    if changed:
        db.commit()
