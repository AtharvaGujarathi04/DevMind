"""User authentication: registration, password hashing, login and JWT handling."""

import base64
import hashlib
import hmac
import json
import os
import time

from server.config import JWT_SECRET, TOKEN_TTL_SECONDS
from server.db import get_connection


class AuthError(Exception):
    """Raised when credentials or tokens are invalid."""


def hash_password(password, salt=None):
    """Hash a password with PBKDF2-HMAC-SHA256 and return (hash, salt)."""
    salt = salt or os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 100_000)
    return digest.hex(), salt


def register_user(email, password):
    """Register a new user account. Raises AuthError if the email is already taken."""
    conn = get_connection()
    if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise AuthError("email already registered")
    password_hash, salt = hash_password(password)
    conn.execute("INSERT INTO users VALUES (?, ?, ?)", (email, password_hash, salt))
    conn.commit()
    return {"email": email}


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def create_jwt(email):
    """Generate a signed HS256 JWT access token for the given user."""
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _b64(json.dumps({"sub": email, "exp": int(time.time()) + TOKEN_TTL_SECONDS}).encode())
    signature = hmac.new(JWT_SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64(signature)}"


def login(email, password):
    """Verify credentials and return a JWT. Raises AuthError on failure."""
    row = get_connection().execute("SELECT password_hash, salt FROM users WHERE email = ?", (email,)).fetchone()
    if not row:
        raise AuthError("invalid credentials")
    candidate, _ = hash_password(password, row[1])
    if not hmac.compare_digest(candidate, row[0]):
        raise AuthError("invalid credentials")
    return create_jwt(email)


def verify_token(token):
    """Validate a JWT signature and expiry, returning the subject email."""
    try:
        header, payload, signature = token.split(".")
    except ValueError as exc:
        raise AuthError("malformed token") from exc
    expected = _b64(hmac.new(JWT_SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, signature):
        raise AuthError("bad signature")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    if claims["exp"] < time.time():
        raise AuthError("token expired")
    return claims["sub"]
