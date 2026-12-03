"""Database connection management."""
import sqlite3

from server.config import DATABASE_URL

_connection = None


def init_db():
    """Initialise the database connection and create the schema if needed."""
    global _connection
    path = DATABASE_URL.replace("sqlite:///", "")
    _connection = sqlite3.connect(path, check_same_thread=False)
    _connection.execute(
        "CREATE TABLE IF NOT EXISTS users (email TEXT PRIMARY KEY, password_hash TEXT, salt TEXT)"
    )
    _connection.execute(
        "CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, email TEXT, total REAL, status TEXT)"
    )
    _connection.commit()
    return _connection


def get_connection():
    """Return the shared database connection, initialising it lazily."""
    if _connection is None:
        return init_db()
    return _connection
