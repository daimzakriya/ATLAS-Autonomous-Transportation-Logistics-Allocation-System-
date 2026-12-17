"""Cryptographic primitives: password hashing (argon2id), JWT access tokens, opaque token hashing."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from roados.config import get_settings
from roados.platform.errors import NotAuthenticated

_hasher = PasswordHasher()  # argon2id with library defaults (memory-hard)

PASSWORD_MIN_LENGTH = 10


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


# A dummy hash so login timing does not reveal whether an e-mail exists.
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-password")


def burn_password_check(password: str) -> None:
    verify_password(_DUMMY_HASH, password)


def new_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """Tokens (refresh, reset, invite, API keys) are stored only as SHA-256 digests."""
    return hashlib.sha256(token.encode()).hexdigest()


def tokens_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)


def create_access_token(user_id: uuid.UUID, session_id: uuid.UUID, extra: dict[str, Any] | None = None) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "sid": str(session_id),
        "iss": s.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=s.access_token_ttl_seconds)).timestamp()),
        "jti": uuid.uuid4().hex,
        "typ": "access",
    }
    if extra:
        claims.update(extra)
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    s = get_settings()
    try:
        claims = jwt.decode(
            token, s.jwt_secret, algorithms=["HS256"], issuer=s.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "sid", "iss"]},
        )
    except jwt.ExpiredSignatureError as e:
        raise NotAuthenticated("Access token expired", code="TOKEN_EXPIRED") from e
    except jwt.PyJWTError as e:
        raise NotAuthenticated("Invalid access token", code="TOKEN_INVALID") from e
    if claims.get("typ") != "access":
        raise NotAuthenticated("Invalid token type", code="TOKEN_INVALID")
    return claims
