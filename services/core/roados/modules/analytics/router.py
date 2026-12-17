from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from roados.modules.analytics import service
from roados.platform.auth import Principal, current_principal, get_db

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


@router.get("/dashboard", summary="Role-aware dashboard computed from live records")
def dashboard(days: int = Query(default=30, ge=1, le=365), p: Principal = Depends(current_principal),
              db: Session = Depends(get_db)) -> dict:
    return service.dashboard(db, p, days)


@router.get("/activity")
def activity(limit: int = Query(default=20, ge=1, le=100), p: Principal = Depends(current_principal),
             db: Session = Depends(get_db)) -> list[dict]:
    return service.recent_activity(db, p, limit)
