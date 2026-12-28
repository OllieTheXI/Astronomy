import socket

import pytest


def test_test_fixture_blocks_socket_connections():
    with pytest.raises(AssertionError, match="network access is forbidden"):
        socket.create_connection(("example.invalid", 443), timeout=0.1)
