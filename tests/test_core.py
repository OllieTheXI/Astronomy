import sqlite3

import astrosolver
from astrosolver.db.setup import connect


def test_package_imports():
    assert astrosolver.__doc__


def test_database_connection_works():
    connection = connect(":memory:")
    try:
        assert isinstance(connection, sqlite3.Connection)
        assert connection.execute("SELECT 1").fetchone() == (1,)
    finally:
        connection.close()


def test_foreign_key_enforcement_is_enabled():
    connection = connect(":memory:")
    try:
        assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
    finally:
        connection.close()
