import socket

import pytest


@pytest.fixture(autouse=True)
def forbid_network_access(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("network access is forbidden in AstroSolver tests")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
