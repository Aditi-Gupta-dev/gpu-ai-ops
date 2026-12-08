"""Authentication endpoints: signup, signin, refresh, and current user profile."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.core.auth import (
    create_token,
    decode_token,
    get_current_user,
    hash_password,
    verify_password,
)
from backend.core.config import get_settings
from backend.core.database import UserModel, get_db
from backend.core.schemas import (
    AuthTokensResponse,
    RefreshRequest,
    SignInRequest,
    SignUpRequest,
    UserProfile,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _issue_tokens(user: UserModel) -> AuthTokensResponse:
    settings = get_settings()
    access = create_token(
        user, "access", timedelta(minutes=settings.access_token_expire_minutes)
    )
    refresh = create_token(
        user, "refresh", timedelta(days=settings.refresh_token_expire_days)
    )
    return AuthTokensResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in_seconds=settings.access_token_expire_minutes * 60,
        user=UserProfile.model_validate(user),
    )


@router.post("/signup", response_model=AuthTokensResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignUpRequest, db: Session = Depends(get_db)) -> AuthTokensResponse:
    email_norm = payload.email.strip().lower()
    existing = db.query(UserModel).filter(UserModel.email == email_norm).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email already exists.",
        )

    user = UserModel(
        email=email_norm,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _issue_tokens(user)


@router.post("/signin", response_model=AuthTokensResponse)
def signin(payload: SignInRequest, db: Session = Depends(get_db)) -> AuthTokensResponse:
    email_norm = payload.email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == email_norm).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated.",
        )
    return _issue_tokens(user)


@router.post("/demo", response_model=AuthTokensResponse)
def demo_signin(db: Session = Depends(get_db)) -> AuthTokensResponse:
    """Sign in using the demo operator account configured in .env."""
    settings = get_settings()
    email_norm = settings.demo_operator_email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == email_norm).first()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo operator account is not available.",
        )
    return _issue_tokens(user)


@router.post("/demo-finance", response_model=AuthTokensResponse)
def demo_finance_signin(db: Session = Depends(get_db)) -> AuthTokensResponse:
    """Sign in using the demo Finance Controller account configured in .env."""
    settings = get_settings()
    email_norm = settings.demo_finance_email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == email_norm).first()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo Finance account is not available.",
        )
    return _issue_tokens(user)


@router.post("/demo-compute-sre", response_model=AuthTokensResponse)
def demo_compute_sre_signin(db: Session = Depends(get_db)) -> AuthTokensResponse:
    """Sign in using the Compute & Fabric SRE RBAC demo account."""
    settings = get_settings()
    email_norm = settings.demo_compute_sre_email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == email_norm).first()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo Compute SRE account is not available.",
        )
    return _issue_tokens(user)


@router.post("/demo-facilities-ops", response_model=AuthTokensResponse)
def demo_facilities_ops_signin(db: Session = Depends(get_db)) -> AuthTokensResponse:
    """Sign in using the Cooling & Facilities Ops RBAC demo account."""
    settings = get_settings()
    email_norm = settings.demo_facilities_ops_email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == email_norm).first()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo Facilities Ops account is not available.",
        )
    return _issue_tokens(user)


@router.post("/refresh", response_model=AuthTokensResponse)
def refresh_token(payload: RefreshRequest, db: Session = Depends(get_db)) -> AuthTokensResponse:
    claims = decode_token(payload.refresh_token, expected_type="refresh")
    user = db.get(UserModel, int(claims["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh session.",
        )
    return _issue_tokens(user)


@router.get("/me", response_model=UserProfile)
def me(user: UserModel = Depends(get_current_user)) -> UserProfile:
    return UserProfile.model_validate(user)
