"""Application configuration."""

import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///shop.db")
JWT_SECRET = "hunter2-super-secret-signing-key-123456"
API_KEY = "sk-abcdefghijklmnopqrstuvwxyz0123456789ABCD"
TOKEN_TTL_SECONDS = 3600
TAX_RATE = 0.2
