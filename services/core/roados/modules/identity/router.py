from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from roados.modules.identity import service
from roados.modules.identity.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    ChangePasswordRequest,
    LoginRequest,
    LogoutRequest,
    MembershipOut,
    MeOut,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    SessionOut,
    TokenPair,
    TokenRequest,
    UserOut,
)
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1", tags=["identity"])


def _pair(user, tokens) -> TokenPair:  # type: ignore[no-untyped-def]
    return TokenPair(access_token=tokens["access_token"], refresh_token=tokens["refresh_token"],
                     expires_in=tokens["expires_in"], user=UserOut.model_validate(user))


@router.post("/auth/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED,
             summary="Register a user (optionally with a new organisation, which starts PENDING_VERIFICATION)")
def register(req: RegisterRequest, db: Session = Depends(get_db)) -> TokenPair:
    user, tokens = service.register(db, req)
    commit(db)
    return _pair(user, tokens)


@router.post("/auth/login", response_model=TokenPair)
def login(req: LoginRequest, db: Session = Depends(get_db)) -> TokenPair:
    user, tokens = service.login(db, req.email, req.password)
    commit(db)
    return _pair(user, tokens)


@router.post("/auth/refresh", response_model=TokenPair, summary="Rotate refresh token (reuse revokes the chain)")
def refresh(req: RefreshRequest, db: Session = Depends(get_db)) -> TokenPair:
    user, tokens = service.refresh(db, req.refresh_token)
    commit(db)
    return _pair(user, tokens)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def logout(_: LogoutRequest | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> None:
    service.logout(db, p)
    commit(db)


@router.get("/auth/me", response_model=MeOut)
def me(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> MeOut:
    user = service.get_user(db, p.user_id)  # type: ignore[arg-type]
    return MeOut(
        user=UserOut.model_validate(user),
        memberships=[MembershipOut(org_id=m.org_id, org_name=m.org_name, org_type=m.org_type.value,
                                   org_status=m.org_status, roles=m.roles, is_demo=m.is_demo) for m in p.memberships],
        active_org_id=p.org_id, active_org_type=p.org_type.value if p.org_type else None,
        roles=p.roles, permissions=sorted(p.permissions),
    )


@router.post("/auth/verify-email", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def verify_email(req: TokenRequest, db: Session = Depends(get_db)) -> None:
    service.verify_email(db, req.token)
    commit(db)


@router.post("/auth/resend-verification", status_code=status.HTTP_202_ACCEPTED)
def resend_verification(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    service.send_verification_email(db, service.get_user(db, p.user_id))  # type: ignore[arg-type]
    commit(db)
    return {"status": "queued"}


@router.post("/auth/password-reset/request", status_code=status.HTTP_202_ACCEPTED,
             summary="Always 202 - never reveals whether the e-mail exists")
def password_reset_request(req: PasswordResetRequest, db: Session = Depends(get_db)) -> dict:
    service.request_password_reset(db, req.email)
    commit(db)
    return {"status": "If the account exists, a reset link has been sent"}


@router.post("/auth/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def password_reset_confirm(req: PasswordResetConfirm, db: Session = Depends(get_db)) -> None:
    service.confirm_password_reset(db, req.token, req.new_password)
    commit(db)


@router.post("/auth/change-password", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def change_password(req: ChangePasswordRequest, p: Principal = Depends(current_principal),
                    db: Session = Depends(get_db)) -> None:
    service.change_password(db, p, req.current_password, req.new_password)
    commit(db)


@router.get("/auth/sessions", response_model=list[SessionOut])
def sessions(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[SessionOut]:
    return [SessionOut.model_validate(s).model_copy(update={"current": s.id == p.session_id})
            for s in service.list_sessions(db, p)]


@router.delete("/auth/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def revoke_session(session_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> None:
    service.revoke_session(db, p, session_id)
    commit(db)


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED,
             summary="Create an integration key for a telematics provider or the GPS simulator (shown once)")
def create_api_key(req: ApiKeyCreate, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> ApiKeyCreated:
    key, raw = service.create_api_key(db, p, req)
    commit(db)
    return ApiKeyCreated(**ApiKeyOut.model_validate(key).model_dump(), key=raw)


@router.get("/api-keys", response_model=list[ApiKeyOut])
def list_api_keys(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[ApiKeyOut]:
    return [ApiKeyOut.model_validate(k) for k in service.list_api_keys(db, p)]


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def revoke_api_key(key_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> None:
    service.revoke_api_key(db, p, key_id)
    commit(db)
