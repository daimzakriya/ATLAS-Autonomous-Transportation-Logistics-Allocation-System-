"""Identity: users, credentials, sessions (rotating refresh tokens), verification and reset tokens, API keys."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.modules.identity.models import ApiKey, User, UserToken
from roados.modules.identity.models import Session as AuthSession
from roados.modules.identity.schemas import ApiKeyCreate, RegisterRequest
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, NotAuthenticated, NotFound, PermissionDenied, ValidationFailed
from roados.platform.events import emit
from roados.platform.rbac import OrgType, P
from roados.platform.security import (
    burn_password_check,
    create_access_token,
    hash_password,
    hash_token,
    new_opaque_token,
    verify_password,
)
from roados.platform.tx import audit, request_meta


def _now() -> datetime:
    return datetime.now(UTC)


def get_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    return user


def find_user_by_email(db: Session, email: str) -> User | None:
    return db.execute(select(User).where(func.lower(User.email) == email.lower())).scalar_one_or_none()


def create_user(db: Session, *, email: str, password: str, full_name: str, phone: str | None = None,
                verified: bool = False) -> User:
    if find_user_by_email(db, email):
        raise Conflict("An account with this e-mail already exists", code="EMAIL_TAKEN")
    user = User(email=email.lower(), password_hash=hash_password(password), full_name=full_name, phone=phone,
                email_verified_at=_now() if verified else None)
    db.add(user)
    db.flush()
    emit(db, "UserRegistered", {"user_id": user.id, "email": user.email}, aggregate_type="user", aggregate_id=user.id)
    return user


def register(db: Session, req: RegisterRequest) -> tuple[User, dict]:
    from roados.modules.organizations import service as orgs

    user = create_user(db, email=req.email, password=req.password, full_name=req.full_name, phone=req.phone)
    if req.organization:
        org = orgs.create_organization(db, owner=user, name=req.organization.name,
                                       org_type=OrgType(req.organization.type), city=req.organization.city,
                                       registration_number=req.organization.registration_number,
                                       phone=req.organization.phone, email=user.email)
        audit(db, None, "organization.registered", "organization", org.id, {"name": org.name, "type": org.type},
              org_id=org.id)
    send_verification_email(db, user)
    tokens = issue_session(db, user)
    return user, tokens


def issue_session(db: Session, user: User, family_id: uuid.UUID | None = None) -> dict:
    s = get_settings()
    meta = request_meta.get()
    refresh = new_opaque_token()
    sess = AuthSession(user_id=user.id, family_id=family_id or uuid.uuid4(), refresh_token_hash=hash_token(refresh),
                       user_agent=(meta.get("ua") or "")[:255] or None, ip_address=meta.get("ip"),
                       expires_at=_now() + timedelta(seconds=s.refresh_token_ttl_seconds))
    db.add(sess)
    db.flush()
    return {"access_token": create_access_token(user.id, sess.id), "refresh_token": refresh,
            "expires_in": s.access_token_ttl_seconds, "session": sess}


def login(db: Session, email: str, password: str) -> tuple[User, dict]:
    s = get_settings()
    user = find_user_by_email(db, email)
    if user is None:
        burn_password_check(password)
        raise NotAuthenticated("Invalid e-mail or password", code="INVALID_CREDENTIALS")
    if user.locked_until and user.locked_until > _now():
        raise NotAuthenticated("Account temporarily locked after repeated failed logins. Try again later.",
                               code="ACCOUNT_LOCKED")
    if not verify_password(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= s.login_max_failures:
            user.locked_until = _now() + timedelta(seconds=s.login_lockout_seconds)
            user.failed_login_count = 0
        db.commit()
        raise NotAuthenticated("Invalid e-mail or password", code="INVALID_CREDENTIALS")
    if not user.is_active:
        raise NotAuthenticated("Account is disabled", code="USER_INACTIVE")
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = _now()
    tokens = issue_session(db, user)
    audit(db, None, "auth.login", "user", user.id, org_id=None)
    return user, tokens


def refresh(db: Session, raw_refresh: str) -> tuple[User, dict]:
    sess = db.execute(
        select(AuthSession).where(AuthSession.refresh_token_hash == hash_token(raw_refresh)).with_for_update()
    ).scalar_one_or_none()
    if sess is None:
        raise NotAuthenticated("Invalid refresh token", code="REFRESH_INVALID")
    if sess.revoked_at is not None:
        if sess.revoked_reason == "ROTATED":
            # A rotated token was presented again: assume theft, revoke the whole family.
            db.execute(update(AuthSession).where(AuthSession.family_id == sess.family_id,
                                                 AuthSession.revoked_at.is_(None))
                       .values(revoked_at=_now(), revoked_reason="REUSE_DETECTED"))
            audit(db, None, "auth.refresh_reuse_detected", "user", sess.user_id, org_id=None)
            db.commit()
            raise NotAuthenticated("Refresh token reuse detected; all sessions in this chain were revoked",
                                   code="REFRESH_REUSED")
        raise NotAuthenticated("Session revoked", code="SESSION_REVOKED")
    if sess.expires_at < _now():
        raise NotAuthenticated("Refresh token expired", code="REFRESH_EXPIRED")
    user = get_user(db, sess.user_id)
    if not user.is_active:
        raise NotAuthenticated("Account is disabled", code="USER_INACTIVE")
    tokens = issue_session(db, user, family_id=sess.family_id)
    sess.revoked_at = _now()
    sess.revoked_reason = "ROTATED"
    sess.replaced_by_id = tokens["session"].id
    sess.last_used_at = _now()
    return user, tokens


def logout(db: Session, principal: Principal) -> None:
    sess = db.get(AuthSession, principal.session_id)
    if sess and sess.revoked_at is None:
        sess.revoked_at = _now()
        sess.revoked_reason = "LOGOUT"


def list_sessions(db: Session, principal: Principal) -> list[AuthSession]:
    return list(db.execute(
        select(AuthSession).where(AuthSession.user_id == principal.user_id, AuthSession.revoked_at.is_(None),
                                  AuthSession.expires_at > _now()).order_by(AuthSession.created_at.desc())
    ).scalars())


def revoke_session(db: Session, principal: Principal, session_id: uuid.UUID) -> None:
    sess = db.get(AuthSession, session_id)
    if sess is None or sess.user_id != principal.user_id:
        raise NotFound("Session not found")
    sess.revoked_at = _now()
    sess.revoked_reason = "USER_REVOKED"


def _new_user_token(db: Session, user: User, purpose: str, ttl: timedelta) -> str:
    raw = new_opaque_token()
    db.execute(update(UserToken).where(UserToken.user_id == user.id, UserToken.purpose == purpose,
                                       UserToken.used_at.is_(None)).values(used_at=_now()))
    db.add(UserToken(user_id=user.id, purpose=purpose, token_hash=hash_token(raw), expires_at=_now() + ttl))
    return raw


def _consume_user_token(db: Session, raw: str, purpose: str) -> User:
    tok = db.execute(select(UserToken).where(UserToken.token_hash == hash_token(raw), UserToken.purpose == purpose)
                     .with_for_update()).scalar_one_or_none()
    if tok is None or tok.used_at is not None or tok.expires_at < _now():
        raise ValidationFailed("This link is invalid or has expired", code="TOKEN_INVALID")
    tok.used_at = _now()
    return get_user(db, tok.user_id)


def send_verification_email(db: Session, user: User) -> None:
    from roados.modules.notifications import service as notifications

    if user.email_verified_at:
        return
    raw = _new_user_token(db, user, "EMAIL_VERIFY", timedelta(hours=24))
    link = f"{get_settings().public_web_url}/verify-email?token={raw}"
    notifications.send_transactional_email(
        db, user, subject="Verify your RoadOS e-mail address",
        body=f"Hello {user.full_name},\n\nConfirm your e-mail address for RoadOS:\n{link}\n\nThis link expires in 24 hours.",
        kind="auth.email_verification")


def verify_email(db: Session, raw: str) -> User:
    user = _consume_user_token(db, raw, "EMAIL_VERIFY")
    user.email_verified_at = user.email_verified_at or _now()
    audit(db, None, "auth.email_verified", "user", user.id, org_id=None)
    return user


def request_password_reset(db: Session, email: str) -> None:
    from roados.modules.notifications import service as notifications

    user = find_user_by_email(db, email)
    if user is None or not user.is_active:
        return  # never reveal whether an account exists
    raw = _new_user_token(db, user, "PASSWORD_RESET", timedelta(minutes=30))
    link = f"{get_settings().public_web_url}/reset-password?token={raw}"
    notifications.send_transactional_email(
        db, user, subject="Reset your RoadOS password",
        body=f"Hello {user.full_name},\n\nReset your password here (valid 30 minutes):\n{link}\n\n"
             "If you did not request this, you can ignore this e-mail.",
        kind="auth.password_reset")


def confirm_password_reset(db: Session, raw: str, new_password: str) -> None:
    user = _consume_user_token(db, raw, "PASSWORD_RESET")
    user.password_hash = hash_password(new_password)
    user.failed_login_count = 0
    user.locked_until = None
    db.execute(update(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
               .values(revoked_at=_now(), revoked_reason="PASSWORD_RESET"))
    audit(db, None, "auth.password_reset", "user", user.id, org_id=None)


def change_password(db: Session, principal: Principal, current: str, new: str) -> None:
    user = get_user(db, principal.user_id)  # type: ignore[arg-type]
    if not verify_password(user.password_hash, current):
        raise ValidationFailed("Current password is incorrect", code="INVALID_CREDENTIALS")
    user.password_hash = hash_password(new)
    db.execute(update(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None),
                                         AuthSession.id != principal.session_id)
               .values(revoked_at=_now(), revoked_reason="PASSWORD_CHANGED"))
    audit(db, principal, "auth.password_changed", "user", user.id)


# ------------------------------------------------------------------------------------------------ API keys
def create_api_key(db: Session, principal: Principal, req: ApiKeyCreate) -> tuple[ApiKey, str]:
    principal.require(P.ORG_MANAGE)
    org_id = principal.require_active_org(OrgType.CARRIER)
    raw = "rdk_" + new_opaque_token(30)
    key = ApiKey(org_id=org_id, name=req.name, prefix=raw[:12], key_hash=hash_token(raw), scopes=sorted(set(req.scopes)),
                 created_by=principal.user_id, description=req.description,
                 expires_at=_now() + timedelta(days=req.expires_in_days) if req.expires_in_days else None)
    db.add(key)
    db.flush()
    audit(db, principal, "api_key.created", "api_key", key.id, {"name": req.name, "scopes": key.scopes})
    return key, raw


def list_api_keys(db: Session, principal: Principal) -> list[ApiKey]:
    principal.require(P.ORG_MANAGE)
    return list(db.execute(select(ApiKey).where(ApiKey.org_id == principal.require_org())
                           .order_by(ApiKey.created_at.desc())).scalars())


def revoke_api_key(db: Session, principal: Principal, key_id: uuid.UUID) -> None:
    principal.require(P.ORG_MANAGE)
    key = db.get(ApiKey, key_id)
    if key is None or key.org_id != principal.org_id:
        raise NotFound("API key not found")
    if key.revoked_at:
        raise Conflict("API key already revoked")
    key.revoked_at = _now()
    from roados.platform.auth import forget_api_key

    forget_api_key(key.key_hash)  # immediate in this process; other processes within API_KEY_CACHE_SECONDS
    audit(db, principal, "api_key.revoked", "api_key", key.id)


def ensure_not_self(principal: Principal, user_id: uuid.UUID) -> None:
    if principal.user_id == user_id:
        raise PermissionDenied("You cannot perform this action on your own account")
