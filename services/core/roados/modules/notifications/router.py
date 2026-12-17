from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from roados.modules.notifications import service
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


class ReadIn(BaseModel):
    ids: list[uuid.UUID] | None = None


class PrefIn(BaseModel):
    event_type: str
    channel: Literal["IN_APP", "EMAIL", "PUSH"]
    enabled: bool


@router.get("")
def inbox(unread_only: bool = False, limit: int = Query(default=50, ge=1, le=200), p: Principal = Depends(current_principal),
          db: Session = Depends(get_db)) -> dict:
    items, unread = service.inbox(db, p, unread_only, limit)
    return {"unread": unread, "items": [{c: getattr(n, c) for c in ("id", "event_type", "title", "body", "severity",
                                                                     "entity_type", "entity_id", "link", "read_at",
                                                                     "created_at", "org_id")} for n in items]}


@router.post("/read")
def mark_read(req: ReadIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    n = service.mark_read(db, p, req.ids)
    commit(db)
    return {"updated": n}


@router.get("/preferences")
def preferences(p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    from roados.platform.event_catalog import CATALOG

    return {"preferences": [{"event_type": x.event_type, "channel": x.channel, "enabled": x.enabled}
                            for x in service.get_preferences(db, p)],
            "email_defaults": sorted(service.EMAIL_BY_DEFAULT), "event_types": sorted(CATALOG),
            "channels": {"IN_APP": True, "EMAIL": True, "PUSH": False}}


@router.put("/preferences")
def set_preference(req: PrefIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    service.set_preference(db, p, req.event_type, req.channel, req.enabled)
    commit(db)
    return {"ok": True}
