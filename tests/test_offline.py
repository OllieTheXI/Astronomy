import socket

import pytest


def test_test_fixture_blocks_socket_connections():
    with pytest.raises(AssertionError, match="network access is forbidden"):
        socket.create_connection(("example.invalid", 443), timeout=0.1)


def test_test_fixture_blocks_udp_sends():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        with pytest.raises(AssertionError, match="network access is forbidden"):
            client.sendto(b"offline check", ("127.0.0.1", 9))
