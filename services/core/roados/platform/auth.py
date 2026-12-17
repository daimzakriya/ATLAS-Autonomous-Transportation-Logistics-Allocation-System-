"""Authentication & authorization dependencies.

Every request resolves to a Principal: a user (JWT bearer) acting in one active organisation (X-Org-Id header,
defaulting to the user's first active membership), or an integration API key bound to one organisation.
Authorization is always checked server-side via `principal.require(...)`.
"""
from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import Depends, Header, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from roados.config import get_settings
from roados.db import session_factory
from roados.platform.errors import NotAuthenticated, PermissionDenied
from roados.platform.rbac import OrgType, P, permissions_for
from roados.platform.security import decode_access_token, hash_token


@dataclass
class Membership:
    org_id: uuid.UUID
    org_name: str
    org_type: OrgType
    org_status: str
    roles: list[str]
    is_demo: bool


@dataclass
class Principal:
    kind: str  # USER | API_KEY
    user_id: uuid.UUID | None = None
    api_key_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    email: str | None = None
    full_name: str | None = None
    org_id: uuid.UUID | None = None
    org_type: OrgType | None = None
    org_status: str | None = None
    org_name: str | None = None
    roles: list[str] = field(default_factory=list)
    permissions: frozenset[str] = frozenset()
    memberships: list[Membership] = field(default_factory=list)
    email_verified: bool = False

    @property
    def is_platform_admin(self) -> bool:
        return P.PLATFORM_ADMIN.value in self.permissions

    @property
    def scope_id(self) -> str:
        return str(self.user_id or self.api_key_id)

    def has(self, perm: P | str) -> bool:
        return str(perm) in self.permissions

    def require(self, *perms: P | str) -> Principal:
        missing = [str(p) for p in perms if str(p) not in self.permissions]
        if missing:
            raise PermissionDenied("You do not have permission to perform this action", details={"missing": missing})
        return self

    def require_org(self, *types: OrgType) -> uuid.UUID:
        if self.org_id is None:
            raise PermissionDenied("An active organisation is required", code="NO_ACTIVE_ORGANIZATION")
        if types and self.org_type not in types and not self.is_platform_admin:
            raise PermissionDenied(
                f"This action requires a {' or '.join(t.value for t in types)} organisation",
                code="WRONG_ORGANIZATION_TYPE",
            )
        return self.org_id

    def require_active_org(self, *types: OrgType) -> uuid.UUID:
        org_id = self.require_org(*types)
        if self.org_status != "ACTIVE" and not self.is_platform_admin:
            raise PermissionDenied("Your organisation is not active yet (pending verification or suspended)",
                                   code="ORGANIZATION_NOT_ACTIVE", details={"status": self.org_status})
        return org_id


def get_db() -> Iterator[Session]:
    db = session_factory()()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


def _load_user_principal(db: Session, claims: dict, requested_org: str | None) -> Principal:
    from roados.modules.identity.models import Session as AuthSession
    from roados.modules.identity.models import User
    from roados.modules.organizations.models import Organization, OrganizationMember

    user = db.get(User, uuid.UUID(claims["sub"]))
    if user is None or not user.is_active:
        raise NotAuthenticated("User is inactive", code="USER_INACTIVE")
    sess = db.get(AuthSession, uuid.UUID(claims["sid"]))
    if sess is None or sess.revoked_at is not None:
        raise NotAuthenticated("Session has been revoked", code="SESSION_REVOKED")

    rows = db.execute(
        select(OrganizationMember, Organization)
        .join(Organization, Organization.id == OrganizationMember.org_id)
        .where(OrganizationMember.user_id == user.id, OrganizationMember.status == "ACTIVE")
        .order_by(OrganizationMember.created_at)
    ).all()
    memberships = [
        Membership(org.id, org.name, OrgType(org.type), org.status, sorted(r.role_code for r in m.roles), org.is_demo)
        for m, org in rows
    ]
    p = Principal(kind="USER", user_id=user.id, session_id=sess.id, email=user.email, full_name=user.full_name,
                  memberships=memberships, email_verified=user.email_verified_at is not None)
    active: Membership | None = None
    if requested_org:
        try:
            rid = uuid.UUID(requested_org)
        except ValueError as e:
            raise PermissionDenied("Invalid X-Org-Id") from e
        active = next((m for m in memberships if m.org_id == rid), None)
        if active is None:
            raise PermissionDenied("You are not a member of that organisation", code="NOT_A_MEMBER")
    elif memberships:
        active = memberships[0]
    if active:
        if active.org_status == "SUSPENDED":
            raise PermissionDenied("Organisation is suspended", code="ORGANIZATION_SUSPENDED")
        p.org_id, p.org_type, p.org_status, p.org_name = active.org_id, active.org_type, active.org_status, active.org_name
        p.roles = active.roles
        p.permissions = frozenset(str(x) for x in permissions_for(active.org_type, active.roles))
    return p


# Telematics devices authenticate every GPS batch with an API key. Verified keys are cached per process for
# API_KEY_CACHE_SECONDS (a revoked key stops working within that window, or at once in the process that revoked it),
# and last_used_at is written at most once a minute per key instead of committing on every request.
_key_cache: dict[str, tuple[float, dict]] = {}
_key_last_write: dict[uuid.UUID, float] = {}
_key_lock = threading.Lock()


def forget_api_key(key_hash: str) -> None:
    with _key_lock:
        _key_cache.pop(key_hash, None)


def _verify_api_key(db: Session, key_hash: str) -> dict:
    from roados.modules.identity.models import ApiKey
    from roados.modules.organizations.models import Organization

    key = db.execute(select(ApiKey).where(ApiKey.key_hash == key_hash)).scalar_one_or_none()
    if key is None or key.revoked_at is not None:
        raise NotAuthenticated("Invalid API key", code="API_KEY_INVALID")
    org = db.get(Organization, key.org_id)
    if org is None or org.status != "ACTIVE":
        raise PermissionDenied("API key organisation is not active", code="ORGANIZATION_NOT_ACTIVE")
    return {"api_key_id": key.id, "expires_at": key.expires_at, "org_id": org.id, "org_type": OrgType(org.type),
            "org_status": org.status, "org_name": org.name, "permissions": frozenset(key.scopes)}


def _load_api_key_principal(db: Session, raw_key: str) -> Principal:
    from roados.modules.identity.models import ApiKey

    key_hash = hash_token(raw_key)
    ttl = get_settings().api_key_cache_seconds
    mono = time.monotonic()
    hit = _key_cache.get(key_hash) if ttl > 0 else None
    if hit and hit[0] > mono:
        k = hit[1]
    else:
        k = _verify_api_key(db, key_hash)
        if ttl > 0:
            with _key_lock:
                if len(_key_cache) > 10_000:
                    _key_cache.clear()
                _key_cache[key_hash] = (mono + ttl, k)
    now = datetime.now(UTC)
    if k["expires_at"] and k["expires_at"] < now:
        forget_api_key(key_hash)
        raise NotAuthenticated("Invalid API key", code="API_KEY_INVALID")
    if mono - _key_last_write.get(k["api_key_id"], -1e9) >= 60:
        _key_last_write[k["api_key_id"]] = mono
        db.execute(update(ApiKey).where(ApiKey.id == k["api_key_id"]).values(last_used_at=now))
        db.commit()
    return Principal(kind="API_KEY", api_key_id=k["api_key_id"], org_id=k["org_id"], org_type=k["org_type"],
                     org_status=k["org_status"], org_name=k["org_name"], permissions=k["permissions"])


def current_principal(
    request: Request,
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
) -> Principal:
    if x_api_key:
        p = _load_api_key_principal(db, x_api_key)
    elif authorization and authorization.lower().startswith("bearer "):
        claims = decode_access_token(authorization.split(" ", 1)[1].strip())
        p = _load_user_principal(db, claims, x_org_id)
    else:
        raise NotAuthenticated("Authentication required")
    request.state.principal = p
    return p


def optional_principal(
    request: Request,
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
) -> Principal | None:
    if not authorization:
        return None
    return current_principal(request, db, authorization, None, x_org_id)


def require(*perms: P):
    """Dependency factory: `Depends(require(P.SHIPMENTS_READ))`."""

    def dep(p: Principal = Depends(current_principal)) -> Principal:
        return p.require(*perms)

    return dep
