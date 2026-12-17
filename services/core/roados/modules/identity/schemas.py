from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from roados.platform.security import PASSWORD_MIN_LENGTH


def _strong(pw: str) -> str:
    if len(pw) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {PASSWORD_MIN_LENGTH} characters")
    classes = sum([any(c.islower() for c in pw), any(c.isupper() for c in pw), any(c.isdigit() for c in pw),
                   any(not c.isalnum() for c in pw)])
    if classes < 3:
        raise ValueError("Password must mix at least three of: lowercase, uppercase, digits, symbols")
    return pw


class OrgRegistration(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    type: Literal["SHIPPER", "CARRIER", "ROADSIDE_PROVIDER"]
    city: str = Field(min_length=2, max_length=80)
    registration_number: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=32)


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str = Field(min_length=2, max_length=160)
    phone: str | None = Field(default=None, max_length=32)
    organization: OrgRegistration | None = None

    _pw = field_validator("password")(_strong)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class TokenRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str

    _pw = field_validator("new_password")(_strong)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

    _pw = field_validator("new_password")(_strong)


class MembershipOut(BaseModel):
    org_id: uuid.UUID
    org_name: str
    org_type: str
    org_status: str
    roles: list[str]
    is_demo: bool


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    full_name: str
    phone: str | None
    email_verified_at: datetime | None
    created_at: datetime


class MeOut(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
    active_org_id: uuid.UUID | None
    active_org_type: str | None
    roles: list[str]
    permissions: list[str]


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    user_agent: str | None
    ip_address: str | None
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime
    current: bool = False


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    scopes: list[Literal["tracking:ingest", "simulation:read"]] = ["tracking:ingest"]
    expires_in_days: int | None = Field(default=365, ge=1, le=730)
    description: str | None = None


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str  # shown exactly once
