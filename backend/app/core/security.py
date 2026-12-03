"""Password hashing, JWT handling and symmetric encryption of stored API keys."""

import base64
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import AuthenticationError

_ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    # bcrypt only considers the first 72 bytes; pre-hash so long passphrases are fully used.
    digest = base64.b64encode(hashlib.sha256(password.encode()).digest())
    return bcrypt.hashpw(digest, bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    digest = base64.b64encode(hashlib.sha256(password.encode()).digest())
    try:
        return bcrypt.checkpw(digest, hashed.encode())
    except ValueError:
        return False


def create_access_token(user_id: UUID) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=s.access_token_expire_minutes)}
    return jwt.encode(payload, s.secret_key, algorithm=_ALGORITHM)


def decode_access_token(token: str) -> UUID:
    s = get_settings()
    try:
        payload = jwt.decode(token, s.secret_key, algorithms=[_ALGORITHM])
        return UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise AuthenticationError("Invalid or expired session") from exc


def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(f"devmind-keys:{get_settings().secret_key}".encode()).digest())
    return Fernet(key)


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Stored secret cannot be decrypted (SECRET_KEY changed?)") from exc
