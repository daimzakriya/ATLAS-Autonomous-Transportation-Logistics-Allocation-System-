from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from roados.modules.identity import service as identity
from roados.modules.identity.schemas import TokenPair, UserOut
from roados.modules.organizations import service
from roados.modules.organizations.schemas import (
    AddressIn,
    AddressOut,
    AdminDecision,
    InvitationAccept,
    InvitationCreate,
    InvitationOut,
    MemberOut,
    MemberUpdate,
    OrganizationCreate,
    OrganizationOut,
    OrganizationUpdate,
    ServiceAreaIn,
    ServiceAreaOut,
    SettingsOut,
    SettingsUpdate,
    VerificationOut,
    VerificationSubmit,
)
from roados.platform.auth import Principal, current_principal, get_db, optional_principal
from roados.platform.rbac import OrgType
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1", tags=["organizations"])


@router.post("/organizations", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED,
             summary="Create an additional organisation owned by the current user (starts PENDING_VERIFICATION)")
def create_org(req: OrganizationCreate, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> OrganizationOut:
    org = service.create_organization(db, owner=identity.get_user(db, p.user_id), name=req.name,  # type: ignore[arg-type]
                                      org_type=OrgType(req.type), city=req.city,
                                      registration_number=req.registration_number, phone=req.phone, email=req.email)
    commit(db)
    return OrganizationOut.model_validate(org)


@router.get("/organizations/me", response_model=OrganizationOut)
def my_org(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> OrganizationOut:
    return OrganizationOut.model_validate(service.get_org(db, p.require_org()))


@router.patch("/organizations/me", response_model=OrganizationOut)
def update_my_org(req: OrganizationUpdate, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> OrganizationOut:
    org = service.update_org(db, p, req)
    commit(db)
    return OrganizationOut.model_validate(org)


@router.get("/organizations/me/members", response_model=list[MemberOut])
def members(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[MemberOut]:
    return [MemberOut(**m) for m in service.list_members(db, p)]


@router.patch("/organizations/me/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def update_member(member_id: uuid.UUID, req: MemberUpdate, p: Principal = Depends(current_principal),
                  db: Session = Depends(get_db)) -> None:
    service.update_member(db, p, member_id, req.roles, req.title)
    commit(db)


@router.delete("/organizations/me/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def remove_member(member_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> None:
    service.remove_member(db, p, member_id)
    commit(db)


@router.post("/organizations/me/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED)
def invite(req: InvitationCreate, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> InvitationOut:
    inv, _ = service.invite(db, p, req)
    commit(db)
    return InvitationOut.model_validate(inv)


@router.get("/organizations/me/invitations", response_model=list[InvitationOut])
def invitations(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[InvitationOut]:
    return [InvitationOut.model_validate(i) for i in service.list_invitations(db, p)]


@router.delete("/organizations/me/invitations/{inv_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def revoke_invitation(inv_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> None:
    service.revoke_invitation(db, p, inv_id)
    commit(db)


@router.post("/invitations/accept", response_model=TokenPair,
             summary="Accept an invitation (signed-in user, or create the account in the same call)")
def accept_invitation(req: InvitationAccept, p: Principal | None = Depends(optional_principal),
                      db: Session = Depends(get_db)) -> TokenPair:
    user = identity.get_user(db, p.user_id) if p and p.user_id else None
    user, _ = service.accept_invitation(db, req.token, user, req.full_name, req.password)
    tokens = identity.issue_session(db, user)
    commit(db)
    return TokenPair(access_token=tokens["access_token"], refresh_token=tokens["refresh_token"],
                     expires_in=tokens["expires_in"], user=UserOut.model_validate(user))


@router.get("/organizations/me/addresses", response_model=list[AddressOut])
def addresses(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[AddressOut]:
    return [AddressOut(**a) for a in service.list_addresses(db, p)]


@router.post("/organizations/me/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
def add_address(req: AddressIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> AddressOut:
    a = service.add_address(db, p, req)
    commit(db)
    return AddressOut(**a)


@router.delete("/organizations/me/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_address(address_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> None:
    service.delete_address(db, p, address_id)
    commit(db)


@router.get("/organizations/me/service-areas", response_model=list[ServiceAreaOut])
def service_areas(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[ServiceAreaOut]:
    return [ServiceAreaOut(**a) for a in service.list_service_areas(db, p.require_org())]


@router.post("/organizations/me/service-areas", response_model=ServiceAreaOut, status_code=status.HTTP_201_CREATED)
def add_service_area(req: ServiceAreaIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> ServiceAreaOut:
    a = service.add_service_area(db, p, req)
    commit(db)
    return ServiceAreaOut(**a)


@router.delete("/organizations/me/service-areas/{area_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_service_area(area_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> None:
    service.delete_service_area(db, p, area_id)
    commit(db)


@router.get("/organizations/me/settings", response_model=SettingsOut)
def get_settings(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> SettingsOut:
    return SettingsOut(settings=service.get_settings_for(db, p.require_org()), defaults=service.DEFAULT_SETTINGS)


@router.put("/organizations/me/settings", response_model=SettingsOut)
def put_settings(req: SettingsUpdate, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> SettingsOut:
    s = service.update_settings(db, p, req.settings)
    commit(db)
    return SettingsOut(settings=s, defaults=service.DEFAULT_SETTINGS)


@router.post("/organizations/me/verification", response_model=VerificationOut, status_code=status.HTTP_201_CREATED)
def submit_verification(req: VerificationSubmit, p: Principal = Depends(current_principal),
                        db: Session = Depends(get_db)) -> VerificationOut:
    v = service.submit_verification(db, p, req.registration_number, req.notes, req.documents)
    commit(db)
    return VerificationOut.model_validate(v)


# ------------------------------------------------------------------------------------------------ admin
admin = APIRouter(prefix="/api/v1/admin", tags=["platform-admin"])


@admin.get("/organizations", response_model=list[OrganizationOut])
def admin_orgs(status_: str | None = Query(default=None, alias="status"), type_: str | None = Query(default=None, alias="type"),
               q: str | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[OrganizationOut]:
    return [OrganizationOut.model_validate(o) for o in service.admin_list_orgs(db, p, status_, type_, q)]


@admin.get("/organizations/{org_id}", response_model=OrganizationOut)
def admin_org(org_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> OrganizationOut:
    p.require("platform:admin")
    return OrganizationOut.model_validate(service.get_org(db, org_id))


@admin.post("/organizations/{org_id}/{decision}", response_model=OrganizationOut)
def admin_decide(org_id: uuid.UUID, decision: str, req: AdminDecision | None = None,
                 p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> OrganizationOut:
    from roados.platform.errors import NotFound

    if decision not in ("approve", "reject", "suspend", "reactivate"):
        raise NotFound("Unknown decision")
    org = service.admin_decide(db, p, org_id, decision, req.reason if req else None)
    commit(db)
    return OrganizationOut.model_validate(org)
