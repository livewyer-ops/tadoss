import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.requests import Request
from tadoss.auth import Authentication
from tadoss.domain.validation import APIError
from tadoss.settings import Settings


def request(header="", query="", method="GET"):
    return Request(
        {
            "type": "http",
            "method": method,
            "path": "/tracks",
            "headers": [(b"authorization", header.encode())],
            "query_string": query.encode(),
        }
    )


def test_auth_requires_explicit_configuration():
    with pytest.raises(ValueError):
        Authentication(Settings())
    auth = Authentication(Settings(api_token="secret", basic_auth_password="password"))
    assert auth.authenticate(request(query="access_token=secret")).admin
    basic = base64.b64encode(b"tadoss:password").decode()
    assert auth.authenticate(request("Basic " + basic)).subject == "tadoss"
    for invalid in [
        request("Bearer secret"),
        request("Basic invalid"),
        request(query="access_token=bad"),
    ]:
        with pytest.raises(APIError) as error:
            auth.authenticate(invalid)
        assert error.value.status == 401


def test_jwt_signature_claims_and_permissions():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    settings = Settings(
        oauth2_issuer="https://issuer.test",
        oauth2_audience="tadoss",
        oauth2_jwks_uri="https://issuer.test/jwks",
    )
    auth = Authentication(settings)
    auth.jwks = Mock(
        get_signing_key_from_jwt=Mock(
            return_value=SimpleNamespace(key=key.public_key())
        )
    )
    claims = {
        "iss": settings.oauth2_issuer,
        "aud": "tadoss",
        "sub": "alice",
        "scope": "tads-api/read",
        "exp": datetime.now(UTC) + timedelta(minutes=5),
    }
    token = jwt.encode(claims, key, algorithm="RS256")
    assert auth.authenticate(request("Bearer " + token)).subject == "alice"
    with pytest.raises(APIError) as error:
        auth.authenticate(request("Bearer " + token, method="POST"))
    assert error.value.status == 403
    for change in [
        {"aud": "wrong"},
        {"iss": "https://wrong.test"},
        {"exp": 0},
        {"sub": ""},
    ]:
        with pytest.raises(APIError) as error:
            auth.authenticate(
                request(
                    "Bearer " + jwt.encode({**claims, **change}, key, algorithm="RS256")
                )
            )
        assert error.value.status == 401


def test_jwks_rotation_and_unavailable_key_server():
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    keys = [
        rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)
    ]
    state = {"index": 0, "unavailable": False, "clock": 1000.0}

    class JWKS(BaseHTTPRequestHandler):
        def do_GET(self):
            if state["unavailable"]:
                self.send_error(503)
                return
            document = json.loads(
                jwt.algorithms.RSAAlgorithm.to_jwk(keys[state["index"]].public_key())
            )
            document.update(kid=str(state["index"]), use="sig", alg="RS256")
            body = json.dumps({"keys": [document]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), JWKS)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        clock_patch = patch(
            "jwt.jwks_client.time", SimpleNamespace(monotonic=lambda: state["clock"])
        )
        clock_patch.start()
        auth = Authentication(
            Settings(
                dev=True,
                oauth2_issuer="https://issuer.test",
                oauth2_audience="tadoss",
                oauth2_jwks_uri=f"http://127.0.0.1:{server.server_port}/keys",
            )
        )
        claims = {
            "iss": "https://issuer.test",
            "aud": "tadoss",
            "sub": "reader",
            "scope": "tads-api/read",
            "exp": datetime.now(UTC) + timedelta(minutes=1),
        }
        for index, key in enumerate(keys):
            state["index"] = index
            state["clock"] += 31
            token = jwt.encode(
                claims, key, algorithm="RS256", headers={"kid": str(index)}
            )
            assert auth.authenticate(request("Bearer " + token)).subject == "reader"
        state["unavailable"] = True
        state["clock"] += 31
        token = jwt.encode(
            claims, keys[0], algorithm="RS256", headers={"kid": "unknown"}
        )
        with pytest.raises(APIError) as error:
            auth.authenticate(request("Bearer " + token))
        assert error.value.status == 401
    finally:
        clock_patch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    "scope_claims,permitted",
    [
        ({"scope": " tads-api/read tads-api/read "}, True),
        ({"scp": "tads-api/read"}, True),
        ({"scope": ["tads-api/read", 42, None, ""]}, True),
        ({"scp": ["tads-api/read"]}, True),
        ({"scope": "", "scp": "tads-api/read"}, False),
        ({"scope": None, "scp": "tads-api/admin"}, False),
        ({"scope": ["tads-api/read tads-api/admin"]}, False),
        ({"scope": {"tads-api/admin": True}}, False),
        ({}, False),
    ],
)
def test_signed_jwt_scope_formats_preserve_operation_permissions(
    scope_claims, permitted
):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    auth = Authentication(
        Settings(
            oauth2_issuer="https://issuer.test",
            oauth2_audience="tadoss",
            oauth2_jwks_uri="https://issuer.test/jwks",
        )
    )
    auth.jwks = Mock(
        get_signing_key_from_jwt=Mock(
            return_value=SimpleNamespace(key=key.public_key())
        )
    )
    claims = {
        "iss": "https://issuer.test",
        "aud": "tadoss",
        "sub": "reader",
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        **scope_claims,
    }
    token = jwt.encode(claims, key, algorithm="RS256")
    if permitted:
        identity = auth.authenticate(request("Bearer " + token))
        assert identity.subject == "reader"
        assert identity.scopes == frozenset({"tads-api/read"})
        assert not identity.admin
    else:
        with pytest.raises(APIError) as error:
            auth.authenticate(request("Bearer " + token))
        assert error.value.status == 403
    for method in ("POST", "DELETE"):
        with pytest.raises(APIError) as error:
            auth.authenticate(request("Bearer " + token, method=method))
        assert error.value.status == 403


def _private_ca_jwks_server(tmp_path, key):
    import ipaddress
    import json
    import ssl
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID

    def certificate(subject, issuer, public_key, signer, *, ca):
        now = datetime.now(UTC)
        builder = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
            .public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(
                x509.BasicConstraints(ca=ca, path_length=None), critical=True
            )
        )
        if not ca:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(
                    [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
                ),
                critical=False,
            )
        return builder.sign(signer, hashes.SHA256())

    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_cert = certificate("test CA", "test CA", ca_key.public_key(), ca_key, ca=True)
    server_cert = certificate(
        "127.0.0.1", "test CA", server_key.public_key(), ca_key, ca=False
    )
    ca_file, cert_file, key_file = (
        tmp_path / "ca.pem",
        tmp_path / "server.pem",
        tmp_path / "server.key",
    )
    ca_file.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    cert_file.write_bytes(server_cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        server_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )

    class JWKS(BaseHTTPRequestHandler):
        def do_GET(self):
            document = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
            document.update(kid="private-ca", use="sig", alg="RS256")
            body = json.dumps({"keys": [document]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), JWKS)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, ca_file


@pytest.mark.parametrize("content", [None, "not a certificate"])
def test_unloadable_oauth2_ca_names_the_setting(tmp_path, content):
    ca_file = tmp_path / "ca.pem"
    if content is not None:
        ca_file.write_text(content)
    settings = Settings(
        oauth2_issuer="https://issuer.test",
        oauth2_audience="tadoss",
        oauth2_jwks_uri="https://issuer.test/jwks",
        oauth2_ssl_root_cert=str(ca_file),
    )
    with pytest.raises(ValueError, match="Invalid TADOSS_OAUTH2_SSL_ROOT_CERT"):
        Authentication(settings)


def test_jwks_over_https_trusts_the_configured_private_ca(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server, ca_file = _private_ca_jwks_server(tmp_path, key)
    oauth = {
        "oauth2_issuer": "https://issuer.test",
        "oauth2_audience": "tadoss",
        "oauth2_jwks_uri": f"https://127.0.0.1:{server.server_port}/keys",
    }
    token = jwt.encode(
        {"iss": "https://issuer.test", "aud": "tadoss", "sub": "alice"},
        key,
        algorithm="RS256",
        headers={"kid": "private-ca"},
    )
    try:
        trusted = Authentication(Settings(**oauth, oauth2_ssl_root_cert=str(ca_file)))
        assert trusted.jwks.get_signing_key_from_jwt(token).key_id == "private-ca"
        untrusted = Authentication(Settings(**oauth))
        with pytest.raises(jwt.PyJWKClientConnectionError):
            untrusted.jwks.get_signing_key_from_jwt(token)
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("status", [503, None])
def test_unavailable_jwks_fails_closed_and_logs_the_cause(caplog, status):
    import socket
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Unavailable(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(503)

        def log_message(self, *_args):
            pass

    if status:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Unavailable)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_port
    else:
        # Bound but not listening, so connections are refused and the port stays ours.
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt.encode(
        {"iss": "https://issuer.test", "aud": "tadoss", "sub": "alice"},
        key,
        algorithm="RS256",
        headers={"kid": "k"},
    )
    auth = Authentication(
        Settings(
            dev=True,
            oauth2_issuer="https://issuer.test",
            oauth2_audience="tadoss",
            oauth2_jwks_uri=f"http://127.0.0.1:{port}/keys",
        )
    )
    try:
        with (
            caplog.at_level("WARNING", logger="tadoss.auth"),
            pytest.raises(APIError) as error,
        ):
            auth.authenticate(request(f"Bearer {token}"))
    finally:
        if status:
            server.shutdown()
            server.server_close()
        else:
            probe.close()
    assert error.value.status == 401
    [record] = [r for r in caplog.records if r.name == "tadoss.auth"]
    assert record.getMessage() == "JWKS endpoint unavailable"
    assert record.exception_type == (
        "HTTPError" if status else "ConnectionRefusedError"
    )
    assert record.http_status == status
    assert record.exc_info is None
    fields = " ".join(str(value) for value in vars(record).values())
    assert f"127.0.0.1:{port}" not in fields and token not in fields


def test_jwks_connection_reset_mid_body_fails_closed_and_logs(caplog):
    import socket
    import struct
    import threading

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def reset_after_headers():
        connection, _ = listener.accept()
        connection.recv(4096)
        connection.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n{"keys": [')
        # Linger 0 makes close send RST, so the client's body read raises
        # ConnectionResetError, which PyJWT does not wrap.
        connection.setsockopt(
            socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
        )
        connection.close()

    thread = threading.Thread(target=reset_after_headers, daemon=True)
    thread.start()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt.encode(
        {"iss": "https://issuer.test", "aud": "tadoss", "sub": "alice"},
        key,
        algorithm="RS256",
        headers={"kid": "k"},
    )
    auth = Authentication(
        Settings(
            dev=True,
            oauth2_issuer="https://issuer.test",
            oauth2_audience="tadoss",
            oauth2_jwks_uri=f"http://127.0.0.1:{listener.getsockname()[1]}/keys",
        )
    )
    try:
        with (
            caplog.at_level("WARNING", logger="tadoss.auth"),
            pytest.raises(APIError) as error,
        ):
            auth.authenticate(request(f"Bearer {token}"))
    finally:
        thread.join(5)
        listener.close()
    assert error.value.status == 401
    [record] = [r for r in caplog.records if r.name == "tadoss.auth"]
    assert record.getMessage() == "JWKS endpoint unavailable"
    assert record.exception_type == "ConnectionResetError"
    assert record.http_status is None
