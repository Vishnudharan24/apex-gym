import hashlib
import json
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.hazmat.primitives import serialization

from . import models

password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)
_DUMMY_PASSWORD_HASH = password_hasher.hash("dummy-password-never-used")


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(hashed: str, password: str) -> bool:
    try:
        return password_hasher.verify(hashed, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_login_password(hashed: str | None, password: str) -> bool:
    return verify_password(hashed or _DUMMY_PASSWORD_HASH, password)


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _key_value(env_name: str, path_name: str) -> str | None:
    value = os.getenv(env_name)
    if value:
        return value.replace("\\n", "\n")
    path = os.getenv(path_name)
    if not path:
        return None
    try:
        return Path(path).read_text()
    except OSError as exc:
        raise RuntimeError("JWT key file is unavailable") from exc


def signing_key():
    value = _key_value("JWT_PRIVATE_KEY", "JWT_PRIVATE_KEY_PATH") or _key_value("JWT_PRIVATE_KEY", "JWT_PRIVATE_KEY_FILE")
    if not value:
        raise RuntimeError("JWT private key is not configured")
    try:
        return serialization.load_pem_private_key(value.encode(), password=None)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("JWT private key is invalid") from exc


def verification_key(kid: str):
    public_keys = os.getenv("JWT_PUBLIC_KEYS")
    if public_keys:
        key_map = json.loads(public_keys)
        if kid not in key_map:
            raise ValueError("Unknown JWT key id")
        value = key_map[kid]
        if not isinstance(value, str):
            raise ValueError("Invalid public key for key id")
        value = value.replace("\\n", "\n")
        return serialization.load_pem_public_key(value.encode())
    if kid != os.getenv("JWT_KID", "default"):
        raise ValueError("Unknown JWT key id")
    value = _key_value("JWT_PUBLIC_KEY", "JWT_PUBLIC_KEY_PATH") or _key_value("JWT_PUBLIC_KEY", "JWT_PUBLIC_KEY_FILE")
    if value:
        return serialization.load_pem_public_key(value.encode())
    return signing_key().public_key()


def create_access_token(user: models.User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "iss": os.getenv("JWT_ISSUER", "apex-gym-api"),
        "aud": os.getenv("JWT_AUDIENCE", "apex-gym-web"),
        "sub": str(user.id),
        "iat": now,
        "exp": now + timedelta(minutes=10),
        "jti": str(uuid.uuid4()),
        "token_version": user.token_version,
        "token_use": "access",
    }
    return jwt.encode(payload, signing_key(), algorithm="RS256", headers={"kid": os.getenv("JWT_KID", "default")})


def decode_access_token(token: str) -> dict:
    headers = jwt.get_unverified_header(token)
    kid = headers.get("kid")
    if not isinstance(kid, str) or not kid:
        raise jwt.InvalidTokenError("Missing key id")
    return jwt.decode(
        token,
        verification_key(kid),
        algorithms=["RS256"],
        issuer=os.getenv("JWT_ISSUER", "apex-gym-api"),
        audience=os.getenv("JWT_AUDIENCE", "apex-gym-web"),
        options={"require": ["iss", "aud", "sub", "iat", "exp", "jti", "token_version", "token_use"]},
    )


def new_secret() -> str:
    return secrets.token_urlsafe(48)
