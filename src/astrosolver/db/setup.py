"""SQLite connection setup."""

import sqlite3
from pathlib import Path


def connect(database: str | Path = "astrosolver.db") -> sqlite3.Connection:
    """Open a SQLite database connection with foreign keys enabled."""
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection
