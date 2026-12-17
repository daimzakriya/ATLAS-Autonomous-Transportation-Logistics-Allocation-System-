from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from roados.modules.customers import service
from roados.modules.customers.schemas import (
    ContactIn,
    ContactOut,
    ContractIn,
    ContractOut,
    CustomerDetail,
    CustomerIn,
    CustomerOut,
    CustomerUpdate,
)
from roados.platform.auth import Principal, current_principal, get_db
from roados.platform.tx import commit

router = APIRouter(prefix="/api/v1/customers", tags=["customers"])


@router.get("", response_model=list[CustomerOut])
def list_(q: str | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[CustomerOut]:
    return [CustomerOut.model_validate(c) for c in service.list_customers(db, p, q)]


@router.post("", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
def create(req: CustomerIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> CustomerOut:
    c = service.create_customer(db, p, req)
    commit(db)
    return CustomerOut.model_validate(c)


@router.get("/{customer_id}", response_model=CustomerDetail)
def detail(customer_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return service.detail(db, p, customer_id)


@router.patch("/{customer_id}", response_model=CustomerOut)
def update(customer_id: uuid.UUID, req: CustomerUpdate, p: Principal = Depends(current_principal),
           db: Session = Depends(get_db)) -> CustomerOut:
    c = service.update_customer(db, p, customer_id, req)
    commit(db)
    return CustomerOut.model_validate(c)


@router.get("/{customer_id}/contacts", response_model=list[ContactOut])
def contacts(customer_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[ContactOut]:
    return [ContactOut.model_validate(c) for c in service.contacts(db, p, customer_id)]


@router.post("/{customer_id}/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
def add_contact(customer_id: uuid.UUID, req: ContactIn, p: Principal = Depends(current_principal),
                db: Session = Depends(get_db)) -> ContactOut:
    c = service.add_contact(db, p, customer_id, req)
    commit(db)
    return ContactOut.model_validate(c)


@router.get("/{customer_id}/contracts", response_model=list[ContractOut])
def contracts(customer_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[ContractOut]:
    return [ContractOut.model_validate(c) for c in service.contracts(db, p, customer_id)]


@router.post("/{customer_id}/contracts", response_model=ContractOut, status_code=status.HTTP_201_CREATED)
def add_contract(customer_id: uuid.UUID, req: ContractIn, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> ContractOut:
    c = service.add_contract(db, p, customer_id, req)
    commit(db)
    return ContractOut.model_validate(c)
