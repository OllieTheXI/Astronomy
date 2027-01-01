import socket

import pytest


@pytest.fixture(autouse=True)
def forbid_network_access(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("network access is forbidden in AstroSolver tests")

    for method in (
        "accept",
        "bind",
        "connect",
        "connect_ex",
        "listen",
        "recv",
        "recv_into",
        "recvfrom",
        "recvfrom_into",
        "send",
        "sendall",
        "sendto",
    ):
        monkeypatch.setattr(socket.socket, method, blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
