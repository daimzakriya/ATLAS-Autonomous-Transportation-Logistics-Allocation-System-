"""Organisations: tenancy, membership, invitations, verification/approval, addresses, service areas, settings."""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from roados.modules.identity.models import User
from roados.modules.organizations.models import (
    MemberRole,
    Organization,
    OrganizationAddress,
    OrganizationInvitation,
    OrganizationMember,
    OrganizationVerification,
    OrgSettings,
    ServiceArea,
)
from roados.modules.organizations.schemas import (
    AddressIn,
    InvitationCreate,
    OrganizationUpdate,
    ServiceAreaIn,
)
from roados.platform.auth import Principal
from roados.platform.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from roados.platform.events import emit
from roados.platform.geo import point, to_latlon
from roados.platform.rbac import OrgType, P, Role, allowed_roles
from roados.platform.security import hash_token, new_opaque_token
from roados.platform.tx import audit

DEFAULT_SETTINGS: dict[str, Any] = {
    "route_deviation_m": 1500,
    "route_deviation_min_seconds": 180,
    "gps_max_accuracy_m": 250,
    "stationary_radius_m": 150,
    "stationary_minutes": 20,
    "gps_lost_minutes": 15,
    "delay_threshold_minutes": 30,
    "roadside_approval_limit": "25000.00",
    "roadside_search_radius_km": 150,
    "service_due_km_threshold": 1000,
    "service_due_days_threshold": 7,
    "document_expiry_warning_days": 30,
    "fuel_anomaly_pct": 25,
    "repeated_breakdown_count": 3,
    "repeated_breakdown_days": 30,
    "offer_validity_hours": 48,
    "reassignment_requires_approval": True,
    "invoice_payment_terms_days": 30,
    "invoice_tax_rate": "0.00",
    # Incident priority rules: base score per incident category (modifiers are added on top, see roadside.service)
    "incident_category_scores": {
        "ACCIDENT": 70, "ENGINE_FAILURE": 45, "MECHANICAL_FAILURE": 40, "TOWING_REQUIREMENT": 45,
        "VEHICLE_OVERHEATING": 35, "TIRE_PUNCTURE": 25, "ELECTRICAL_ISSUE": 25, "BATTERY_FAILURE": 20,
        "FUEL_SHORTAGE": 20, "OTHER_EMERGENCY": 50,
    },
}


def _now() -> datetime:
    return datetime.now(UTC)


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "org"


def get_org(db: Session, org_id: uuid.UUID) -> Organization:
    org = db.get(Organization, org_id)
    if org is None:
        raise NotFound("Organisation not found")
    return org


def create_organization(db: Session, *, owner: User, name: str, org_type: OrgType, city: str,
                        registration_number: str | None = None, phone: str | None = None, email: str | None = None,
                        status: str = "PENDING_VERIFICATION", is_demo: bool = False,
                        roles: list[Role] | None = None) -> Organization:
    if org_type == OrgType.PLATFORM:
        raise PermissionDenied("Platform organisations cannot be self-registered")
    slug = _slugify(name)
    if db.execute(select(Organization.id).where(Organization.slug == slug)).first():
        slug = f"{slug}-{uuid.uuid4().hex[:6]}"
    org = Organization(name=name, slug=slug, type=org_type.value, status=status, city=city,
                       registration_number=registration_number, phone=phone, email=email, is_demo=is_demo,
                       approved_at=_now() if status == "ACTIVE" else None)
    db.add(org)
    db.flush()
    member = OrganizationMember(org_id=org.id, user_id=owner.id, status="ACTIVE")
    member.roles = [MemberRole(role_code=r.value) for r in (roles or [Role.ORG_OWNER])]
    db.add(member)
    db.add(OrganizationVerification(org_id=org.id, status="APPROVED" if status == "ACTIVE" else "PENDING",
                                    submitted_by=owner.id, documents={"registration_number": registration_number}))
    db.add(OrgSettings(org_id=org.id, settings={}))
    center = _city_center(city)
    if center and org_type in (OrgType.CARRIER, OrgType.ROADSIDE_PROVIDER):
        db.add(ServiceArea(org_id=org.id, city=city, center=point(*center), radius_km=Decimal("150")))
    db.flush()
    emit(db, "OrganizationCreated", {"org_id": org.id, "name": org.name, "type": org.type},
         aggregate_type="organization", aggregate_id=org.id, tenant_id=org.id)
    return org


def _city_center(city: str) -> tuple[float, float] | None:
    from roados.modules.routing.service import city_center

    return city_center(city)


def update_org(db: Session, p: Principal, req: OrganizationUpdate) -> Organization:
    p.require(P.ORG_MANAGE)
    org = get_org(db, p.require_org())
    changes = req.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(org, k, v)
    audit(db, p, "organization.updated", "organization", org.id, changes)
    return org


# ---------------------------------------------------------------------------------------------- members
def list_members(db: Session, p: Principal) -> list[dict]:
    org_id = p.require_org()
    rows = db.execute(select(OrganizationMember, User).join(User, User.id == OrganizationMember.user_id)
                      .where(OrganizationMember.org_id == org_id).order_by(OrganizationMember.created_at)).all()
    return [{"id": m.id, "user_id": u.id, "email": u.email, "full_name": u.full_name, "status": m.status,
             "title": m.title, "roles": sorted(r.role_code for r in m.roles), "created_at": m.created_at}
            for m, u in rows]


def _validate_roles(org_type: OrgType, roles: list[str]) -> list[Role]:
    allowed = {r.value for r in allowed_roles(org_type)}
    bad = [r for r in roles if r not in allowed]
    if bad:
        raise ValidationFailed(f"Roles not valid for a {org_type.value} organisation: {', '.join(bad)}",
                               details={"allowed": sorted(allowed)})
    return [Role(r) for r in roles]


def _owner_count(db: Session, org_id: uuid.UUID) -> int:
    return int(db.execute(
        select(func.count()).select_from(MemberRole).join(OrganizationMember, OrganizationMember.id == MemberRole.member_id)
        .where(OrganizationMember.org_id == org_id, OrganizationMember.status == "ACTIVE",
               MemberRole.role_code == Role.ORG_OWNER.value)
    ).scalar_one())


def update_member(db: Session, p: Principal, member_id: uuid.UUID, roles: list[str], title: str | None) -> None:
    p.require(P.MEMBERS_MANAGE)
    org_id = p.require_org()
    member = db.get(OrganizationMember, member_id)
    if member is None or member.org_id != org_id:
        raise NotFound("Member not found")
    new_roles = _validate_roles(p.org_type, roles)  # type: ignore[arg-type]
    was_owner = any(r.role_code == Role.ORG_OWNER.value for r in member.roles)
    if was_owner and Role.ORG_OWNER.value not in p.roles and not p.is_platform_admin:
        raise PermissionDenied("Only an owner can change another owner's roles", code="OWNER_PROTECTED")
    if was_owner and Role.ORG_OWNER not in new_roles and _owner_count(db, org_id) <= 1:
        raise Conflict("An organisation must keep at least one owner", code="LAST_OWNER")
    if Role.ORG_OWNER in new_roles and Role.ORG_OWNER.value not in p.roles and not p.is_platform_admin:
        raise PermissionDenied("Only an owner can grant the owner role")
    member.roles = [MemberRole(role_code=r.value) for r in new_roles]
    member.title = title
    audit(db, p, "member.roles_updated", "organization_member", member.id, {"roles": roles})


def remove_member(db: Session, p: Principal, member_id: uuid.UUID) -> None:
    p.require(P.MEMBERS_MANAGE)
    org_id = p.require_org()
    member = db.get(OrganizationMember, member_id)
    if member is None or member.org_id != org_id:
        raise NotFound("Member not found")
    is_owner = any(r.role_code == Role.ORG_OWNER.value for r in member.roles)
    if is_owner and Role.ORG_OWNER.value not in p.roles and not p.is_platform_admin:
        raise PermissionDenied("Only an owner can remove another owner", code="OWNER_PROTECTED")
    if is_owner and _owner_count(db, org_id) <= 1:
        raise Conflict("An organisation must keep at least one owner", code="LAST_OWNER")
    member.status = "REMOVED"
    audit(db, p, "member.removed", "organization_member", member.id)


def add_member(db: Session, org_id: uuid.UUID, user: User, roles: list[Role]) -> OrganizationMember:
    existing = db.execute(select(OrganizationMember).where(OrganizationMember.org_id == org_id,
                                                           OrganizationMember.user_id == user.id)).scalar_one_or_none()
    if existing:
        existing.status = "ACTIVE"
        existing.roles = [MemberRole(role_code=r.value) for r in roles]
        return existing
    m = OrganizationMember(org_id=org_id, user_id=user.id, status="ACTIVE")
    m.roles = [MemberRole(role_code=r.value) for r in roles]
    db.add(m)
    db.flush()
    return m


def is_member(db: Session, org_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return db.execute(select(OrganizationMember.id).where(
        OrganizationMember.org_id == org_id, OrganizationMember.user_id == user_id,
        OrganizationMember.status == "ACTIVE")).first() is not None


def member_user_ids(db: Session, org_id: uuid.UUID, roles: set[str] | None = None) -> list[uuid.UUID]:
    q = select(OrganizationMember.user_id).where(OrganizationMember.org_id == org_id, OrganizationMember.status == "ACTIVE")
    if roles:
        q = q.join(MemberRole, MemberRole.member_id == OrganizationMember.id).where(MemberRole.role_code.in_(roles))
    return list(dict.fromkeys(db.execute(q).scalars()))


# ------------------------------------------------------------------------------------------ invitations
def invite(db: Session, p: Principal, req: InvitationCreate) -> tuple[OrganizationInvitation, str]:
    from roados.config import get_settings
    from roados.modules.notifications import service as notifications

    p.require(P.MEMBERS_MANAGE)
    org_id = p.require_org()
    roles = _validate_roles(p.org_type, req.roles)  # type: ignore[arg-type]
    if Role.ORG_OWNER in roles and Role.ORG_OWNER.value not in p.roles:
        raise PermissionDenied("Only an owner can invite another owner")
    raw = new_opaque_token()
    inv = OrganizationInvitation(org_id=org_id, email=req.email.lower(), roles=[r.value for r in roles],
                                 token_hash=hash_token(raw), invited_by=p.user_id, expires_at=_now() + timedelta(days=7))
    db.add(inv)
    db.flush()
    org = get_org(db, org_id)
    notifications.send_email_to_address(
        db, req.email, subject=f"You're invited to join {org.name} on RoadOS",
        body=f"{p.full_name} invited you to join {org.name} as {', '.join(inv.roles)}.\n\n"
             f"Accept: {get_settings().public_web_url}/accept-invite?token={raw}\n\nThe invitation expires in 7 days.",
        kind="org.invitation")
    audit(db, p, "invitation.created", "organization_invitation", inv.id, {"email": inv.email, "roles": inv.roles})
    return inv, raw


def list_invitations(db: Session, p: Principal) -> list[OrganizationInvitation]:
    p.require(P.MEMBERS_MANAGE)
    return list(db.execute(select(OrganizationInvitation).where(OrganizationInvitation.org_id == p.require_org())
                           .order_by(OrganizationInvitation.created_at.desc())).scalars())


def revoke_invitation(db: Session, p: Principal, inv_id: uuid.UUID) -> None:
    p.require(P.MEMBERS_MANAGE)
    inv = db.get(OrganizationInvitation, inv_id)
    if inv is None or inv.org_id != p.org_id:
        raise NotFound("Invitation not found")
    inv.status = "REVOKED"
    audit(db, p, "invitation.revoked", "organization_invitation", inv.id)


def accept_invitation(db: Session, raw: str, user: User | None, full_name: str | None, password: str | None) -> tuple[User, Organization]:
    from roados.modules.identity import service as identity

    inv = db.execute(select(OrganizationInvitation).where(OrganizationInvitation.token_hash == hash_token(raw))
                     .with_for_update()).scalar_one_or_none()
    if inv is None or inv.status != "PENDING" or inv.expires_at < _now():
        raise ValidationFailed("This invitation is invalid or has expired", code="INVITATION_INVALID")
    if user is None:
        user = identity.find_user_by_email(db, inv.email)
        if user is not None:
            raise ValidationFailed("An account exists for this e-mail: sign in, then accept the invitation",
                                   code="LOGIN_REQUIRED")
        if not full_name or not password:
            raise ValidationFailed("full_name and password are required to create your account")
        from roados.modules.identity.schemas import _strong

        _strong(password)
        user = identity.create_user(db, email=inv.email, password=password, full_name=full_name, verified=True)
    elif user.email.lower() != inv.email.lower():
        raise PermissionDenied("This invitation was sent to a different e-mail address", code="INVITATION_EMAIL_MISMATCH")
    add_member(db, inv.org_id, user, [Role(r) for r in inv.roles])
    inv.status = "ACCEPTED"
    inv.accepted_at = _now()
    audit(db, None, "invitation.accepted", "organization_invitation", inv.id, {"user_id": str(user.id)}, org_id=inv.org_id)
    return user, get_org(db, inv.org_id)


# --------------------------------------------------------------------------------- addresses & areas
def _address_out(a: OrganizationAddress) -> dict:
    return {"id": a.id, "label": a.label, "kind": a.kind, "line1": a.line1, "city": a.city, "province": a.province,
            "postal_code": a.postal_code, "location": to_latlon(a.location), "contact_name": a.contact_name,
            "contact_phone": a.contact_phone, "created_at": a.created_at}


def list_addresses(db: Session, p: Principal) -> list[dict]:
    return [_address_out(a) for a in db.execute(select(OrganizationAddress).where(
        OrganizationAddress.org_id == p.require_org()).order_by(OrganizationAddress.label)).scalars()]


def add_address(db: Session, p: Principal, req: AddressIn) -> dict:
    p.require(P.ORG_MANAGE)
    center = (req.location.lat, req.location.lon) if req.location else _city_center(req.city)
    a = OrganizationAddress(org_id=p.require_org(), **req.model_dump(exclude={"location"}),
                            location=point(*center) if center else None)
    db.add(a)
    db.flush()
    audit(db, p, "address.created", "organization_address", a.id, {"label": a.label})
    return _address_out(a)


def delete_address(db: Session, p: Principal, address_id: uuid.UUID) -> None:
    p.require(P.ORG_MANAGE)
    a = db.get(OrganizationAddress, address_id)
    if a is None or a.org_id != p.org_id:
        raise NotFound("Address not found")
    db.delete(a)
    audit(db, p, "address.deleted", "organization_address", address_id)


def list_service_areas(db: Session, org_id: uuid.UUID) -> list[dict]:
    return [{"id": s.id, "city": s.city, "center": to_latlon(s.center), "radius_km": s.radius_km}
            for s in db.execute(select(ServiceArea).where(ServiceArea.org_id == org_id).order_by(ServiceArea.city)).scalars()]


def add_service_area(db: Session, p: Principal, req: ServiceAreaIn) -> dict:
    p.require(P.ORG_MANAGE)
    org_id = p.require_org(OrgType.CARRIER, OrgType.ROADSIDE_PROVIDER)
    center = (req.center.lat, req.center.lon) if req.center else _city_center(req.city)
    if center is None:
        raise ValidationFailed("Unknown city; provide center coordinates", code="UNKNOWN_CITY")
    area = ServiceArea(org_id=org_id, city=req.city, center=point(*center), radius_km=req.radius_km)
    db.add(area)
    db.flush()
    audit(db, p, "service_area.created", "service_area", area.id, {"city": req.city, "radius_km": req.radius_km})
    return {"id": area.id, "city": area.city, "center": {"lat": center[0], "lon": center[1]}, "radius_km": area.radius_km}


def delete_service_area(db: Session, p: Principal, area_id: uuid.UUID) -> None:
    p.require(P.ORG_MANAGE)
    a = db.get(ServiceArea, area_id)
    if a is None or a.org_id != p.org_id:
        raise NotFound("Service area not found")
    db.delete(a)
    audit(db, p, "service_area.deleted", "service_area", area_id)


# ------------------------------------------------------------------------------------------ settings
def get_settings_for(db: Session, org_id: uuid.UUID) -> dict[str, Any]:
    row = db.get(OrgSettings, org_id)
    return {**DEFAULT_SETTINGS, **(row.settings if row else {})}


def update_settings(db: Session, p: Principal, values: dict[str, Any]) -> dict[str, Any]:
    p.require(P.ORG_MANAGE)
    org_id = p.require_org()
    unknown = sorted(set(values) - set(DEFAULT_SETTINGS))
    if unknown:
        raise ValidationFailed(f"Unknown settings: {', '.join(unknown)}")
    clean: dict[str, Any] = {}
    for k, v in values.items():
        default = DEFAULT_SETTINGS[k]
        try:
            if isinstance(default, bool):
                clean[k] = bool(v)
            elif isinstance(default, int):
                clean[k] = int(v)
                if clean[k] < 0:
                    raise ValueError
            elif isinstance(default, str):
                clean[k] = str(Decimal(str(v)).quantize(Decimal("0.01")))
            elif isinstance(default, dict):
                if not isinstance(v, dict) or not set(v) <= set(default):
                    raise ValueError
                clean[k] = {**default, **{kk: max(0, min(100, int(vv))) for kk, vv in v.items()}}
        except Exception as e:  # noqa: BLE001
            raise ValidationFailed(f"Invalid value for {k}") from e
    row = db.get(OrgSettings, org_id)
    if row is None:
        row = OrgSettings(org_id=org_id, settings={})
        db.add(row)
    row.settings = {**row.settings, **clean}
    audit(db, p, "settings.updated", "organization", org_id, clean)
    return get_settings_for(db, org_id)


# ------------------------------------------------------------------------------- verification & admin
def submit_verification(db: Session, p: Principal, registration_number: str, notes: str | None,
                        documents: dict | None) -> OrganizationVerification:
    p.require(P.ORG_MANAGE)
    org = get_org(db, p.require_org())
    if org.status == "ACTIVE":
        raise Conflict("Organisation is already verified")
    org.registration_number = registration_number
    v = OrganizationVerification(org_id=org.id, status="PENDING", submitted_by=p.user_id, notes=notes,
                                 documents={**(documents or {}), "registration_number": registration_number})
    db.add(v)
    if org.status == "REJECTED":
        org.status = "PENDING_VERIFICATION"
    audit(db, p, "verification.submitted", "organization", org.id)
    return v


def admin_list_orgs(db: Session, p: Principal, status: str | None, org_type: str | None, q: str | None) -> list[Organization]:
    p.require(P.PLATFORM_ADMIN)
    stmt = select(Organization).where(Organization.type != OrgType.PLATFORM.value)
    if status:
        stmt = stmt.where(Organization.status == status)
    if org_type:
        stmt = stmt.where(Organization.type == org_type)
    if q:
        stmt = stmt.where(Organization.name.ilike(f"%{q}%"))
    return list(db.execute(stmt.order_by(Organization.created_at.desc()).limit(500)).scalars())


def admin_decide(db: Session, p: Principal, org_id: uuid.UUID, decision: str, reason: str | None) -> Organization:
    p.require(P.PLATFORM_ADMIN)
    org = get_org(db, org_id)
    transitions = {
        "approve": ({"PENDING_VERIFICATION", "REJECTED"}, "ACTIVE"),
        "reject": ({"PENDING_VERIFICATION"}, "REJECTED"),
        "suspend": ({"ACTIVE"}, "SUSPENDED"),
        "reactivate": ({"SUSPENDED"}, "ACTIVE"),
    }
    allowed_from, to = transitions[decision]
    if org.status not in allowed_from:
        raise Conflict(f"Cannot {decision} an organisation that is {org.status}", code="INVALID_STATE_TRANSITION")
    prev = org.status
    org.status = to
    if decision in ("suspend", "reject"):
        if not reason:
            raise ValidationFailed("A reason is required")
        org.suspended_reason = reason
    if to == "ACTIVE":
        org.approved_at = org.approved_at or _now()
        org.suspended_reason = None
    pending = db.execute(select(OrganizationVerification).where(OrganizationVerification.org_id == org.id,
                                                               OrganizationVerification.status == "PENDING")).scalars()
    for v in pending:
        if decision in ("approve", "reject"):
            v.status = "APPROVED" if decision == "approve" else "REJECTED"
            v.reviewed_by, v.reviewed_at, v.notes = p.user_id, _now(), reason or v.notes
    if decision in ("approve", "reactivate"):
        emit(db, "OrganizationApproved", {"org_id": org.id, "name": org.name}, aggregate_type="organization",
             aggregate_id=org.id, tenant_id=org.id)
    elif decision == "suspend":
        emit(db, "OrganizationSuspended", {"org_id": org.id, "reason": reason}, aggregate_type="organization",
             aggregate_id=org.id, tenant_id=org.id)
    audit(db, p, f"organization.{decision}", "organization", org.id, {"from": prev, "to": to, "reason": reason},
          org_id=org.id)
    return org
