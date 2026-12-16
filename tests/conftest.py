"""Fixtures over tests/servers.py, so the tests never depend on the internet."""
import shutil

import pytest

from servers import http_server, make_cert, tls_server, trusting  # noqa: F401  (trusting re-exported)


@pytest.fixture(scope="session")
def http_base():
    server = http_server()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _tls(tmp_path_factory, days):
    if not shutil.which("openssl"):
        pytest.skip("openssl not installed")
    key, crt = make_cert(tmp_path_factory.mktemp(f"cert{days}"), days)
    return tls_server(key, crt), crt


@pytest.fixture(scope="session")
def tls_long(tmp_path_factory):
    server, crt = _tls(tmp_path_factory, 200)
    yield server.server_address[1], crt
    server.shutdown()


@pytest.fixture(scope="session")
def tls_short(tmp_path_factory):
    server, crt = _tls(tmp_path_factory, 10)
    yield server.server_address[1], crt
    server.shutdown()
