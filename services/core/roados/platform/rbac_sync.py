"""Mirrors the in-code RBAC mapping into roles/permissions/role_permissions (idempotent)."""
from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from roados.platform.rbac import ROLE_PERMISSIONS, P, Role


def sync_rbac(db: Session) -> None:
    from roados.modules.identity.models import PermissionDef, RoleDef, RolePermission

    for r in Role:
        db.execute(pg_insert(RoleDef).values(code=r.value, description=r.name.replace("_", " ").title())
                   .on_conflict_do_nothing())
    for perm in P:
        db.execute(pg_insert(PermissionDef).values(code=perm.value, description=perm.name.replace("_", " ").title())
                   .on_conflict_do_nothing())
    db.execute(delete(RolePermission))
    for (org_type, role), perms in ROLE_PERMISSIONS.items():
        for perm in perms:
            db.execute(pg_insert(RolePermission).values(org_type=org_type.value, role_code=role.value,
                                                        permission_code=perm.value).on_conflict_do_nothing())
