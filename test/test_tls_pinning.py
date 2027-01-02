"""Tests for TLS certificate pinning and TOFU (known_hosts).

Copyright 2027 Contributors to tnz. All Rights Reserved.

SPDX-License-Identifier: Apache-2.0
"""

import asyncio
import hashlib
import ssl
import pytest

from tnz import tnz


class _FakeSSLObject:
    def __init__(self, cert_der):
        self._cert_der = cert_der

    def getpeercert(self, binary_form=False):
        if binary_form:
            return self._cert_der
        return {}


class _FakeTLSTransport:
    def __init__(self, cert_der, peername=("127.0.0.1", 992)):
        self._cert_der = cert_der
        self._peername = peername
        self.aborted = False
        self._protocol = None

    def get_extra_info(self, name, default=None):
        if name == "ssl_object":
            return _FakeSSLObject(self._cert_der)
        if name == "peername":
            return self._peername
        return default

    def get_protocol(self):
        return self._protocol

    def abort(self):
        self.aborted = True

    def is_closing(self):
        return self.aborted

    def write(self, data):
        pass


def _run_connect(
    monkeypatch, cert_der, host="zos.example.com", port=992
):
    """Run Tnz.connect with a mocked asyncio loop.create_connection."""
    loop = asyncio.new_event_loop()
    transport = _FakeTLSTransport(cert_der, peername=(host, port))
    captured_contexts = []

    async def fake_create_connection(protocol_factory, h, p, ssl=None):
        captured_contexts.append(ssl)
        proto = protocol_factory()
        transport._protocol = proto
        proto.connection_made(transport)
        return transport, proto

    monkeypatch.setattr(
        loop, "create_connection", fake_create_connection
    )
    monkeypatch.setattr(asyncio, "get_event_loop", lambda: loop)

    z = tnz.Tnz()
    monkeypatch.setattr(z, "_Tnz__get_event_loop", lambda: loop)

    try:
        z.connect(host, port, secure=True)
        loop.run_until_complete(z._Tnz__connect_task)
    finally:
        loop.close()

    return z, transport, captured_contexts


def test_no_pin_env_does_not_create_known_hosts(tmp_path, monkeypatch):
    kh = tmp_path / "known_hosts"
    monkeypatch.setenv("SESSION_SSL_KNOWN_HOSTS", str(kh))
    monkeypatch.delenv("SESSION_SSL_PIN", raising=False)
    monkeypatch.delenv("SESSION_SSL_VERIFY", raising=False)

    z, transport, _ = _run_connect(monkeypatch, b"cert-bytes-1")
    assert z.seslost is False
    assert not transport.aborted
    assert not kh.exists()


def test_tofu_saves_fingerprint_and_verifies_subsequent(
    tmp_path, monkeypatch
):
    kh = tmp_path / "sub" / "known_hosts"
    monkeypatch.setenv("SESSION_SSL_KNOWN_HOSTS", str(kh))
    monkeypatch.setenv("SESSION_SSL_PIN", "1")
    monkeypatch.delenv("SESSION_SSL_VERIFY", raising=False)

    cert1 = b"server-cert-1"
    expected_fp = hashlib.sha256(cert1).hexdigest()

    # First connection saves the fingerprint
    z1, t1, _ = _run_connect(monkeypatch, cert1)
    assert z1.seslost is False
    assert not t1.aborted
    assert kh.exists()
    content = kh.read_text(encoding="utf-8")
    assert f"zos.example.com:992 sha256:{expected_fp}" in content

    # Subsequent connection without SESSION_SSL_PIN still checks pin
    monkeypatch.delenv("SESSION_SSL_PIN", raising=False)
    z2, t2, _ = _run_connect(monkeypatch, cert1)
    assert z2.seslost is False
    assert not t2.aborted


def test_mismatch_refuses_connection_and_shows_both_fingerprints(
    tmp_path, monkeypatch
):
    kh = tmp_path / "known_hosts"
    monkeypatch.setenv("SESSION_SSL_KNOWN_HOSTS", str(kh))
    monkeypatch.setenv("SESSION_SSL_PIN", "1")
    monkeypatch.delenv("SESSION_SSL_VERIFY", raising=False)

    cert1 = b"original-cert"
    cert2 = b"spoofed-cert"
    fp1 = hashlib.sha256(cert1).hexdigest()
    fp2 = hashlib.sha256(cert2).hexdigest()

    z1, _, _ = _run_connect(monkeypatch, cert1)
    assert z1.seslost is False

    # Even with SESSION_SSL_PIN unset, mismatch must fail
    monkeypatch.delenv("SESSION_SSL_PIN", raising=False)
    z2, t2, _ = _run_connect(monkeypatch, cert2)
    assert t2.aborted
    assert isinstance(z2.seslost, tuple)
    exc_type, exc_val, _ = z2.seslost
    assert issubclass(exc_type, ssl.SSLError)
    msg = str(exc_val)
    assert fp1 in msg
    assert fp2 in msg


def test_verify_cert_with_pin_env_and_existing_pin(
    tmp_path, monkeypatch
):
    kh = tmp_path / "known_hosts"
    monkeypatch.setenv("SESSION_SSL_KNOWN_HOSTS", str(kh))
    monkeypatch.setenv("SESSION_SSL_VERIFY", "cert")
    monkeypatch.setenv("SESSION_SSL_PIN", "1")

    cert1 = b"internal-ca-cert"
    fp1 = hashlib.sha256(cert1).hexdigest()

    # First connection: no pin yet, so CERT_REQUIRED is used
    z1, _, ctxs1 = _run_connect(monkeypatch, cert1)
    assert z1.seslost is False
    assert ctxs1[0].verify_mode == ssl.CERT_REQUIRED
    assert f"zos.example.com:992 sha256:{fp1}" in kh.read_text(
        encoding="utf-8"
    )

    # Subsequent connection: pin exists, trusted without CA
    z2, t2, ctxs2 = _run_connect(monkeypatch, cert1)
    assert z2.seslost is False
    assert not t2.aborted
    assert ctxs2[0].verify_mode == ssl.CERT_NONE

    # Mismatched cert still rejected
    z3, t3, _ = _run_connect(monkeypatch, b"other-cert")
    assert t3.aborted
    assert isinstance(z3.seslost, tuple)
    assert issubclass(z3.seslost[0], ssl.SSLError)


def test_ipv6_and_colon_fingerprint_normalization(
    tmp_path, monkeypatch
):
    kh = tmp_path / "known_hosts"
    cert = b"ipv6-cert"
    fp = hashlib.sha256(cert).hexdigest()
    colon_fp = ":".join(
        fp[i:i + 2] for i in range(0, len(fp), 2)
    ).upper()
    kh.write_text(f"[::1]:992 {colon_fp}\n", encoding="utf-8")

    monkeypatch.setenv("SESSION_SSL_KNOWN_HOSTS", str(kh))
    monkeypatch.delenv("SESSION_SSL_PIN", raising=False)

    z, t, _ = _run_connect(monkeypatch, cert, host="::1", port=992)
    assert z.seslost is False
    assert not t.aborted


def test_start_tls_verifies_pin(tmp_path, monkeypatch):
    kh = tmp_path / "known_hosts"
    cert1 = b"starttls-cert-1"
    cert2 = b"starttls-cert-2"
    fp1 = hashlib.sha256(cert1).hexdigest()
    fp2 = hashlib.sha256(cert2).hexdigest()
    kh.write_text(
        f"zos.example.com:23 sha256:{fp1}\n", encoding="utf-8"
    )

    monkeypatch.setenv("SESSION_SSL_KNOWN_HOSTS", str(kh))
    monkeypatch.delenv("SESSION_SSL_PIN", raising=False)
    monkeypatch.delenv("SESSION_SSL_VERIFY", raising=False)

    loop = asyncio.new_event_loop()
    plain_transport = _FakeTLSTransport(
        None, peername=("zos.example.com", 23)
    )
    tls_transport = _FakeTLSTransport(
        cert2, peername=("zos.example.com", 23)
    )

    async def fake_start_tls(transport, protocol, context,
                             server_hostname=None):
        return tls_transport

    monkeypatch.setattr(loop, "start_tls", fake_start_tls)
    monkeypatch.setattr(asyncio, "get_event_loop", lambda: loop)

    z = tnz.Tnz()
    z._Tnz__host = "zos.example.com"
    z._Tnz__port = 23
    z._transport = plain_transport
    z._event = asyncio.Event()
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    try:
        loop.run_until_complete(z._Tnz__start_tls(ctx))
    finally:
        loop.close()

    assert tls_transport.aborted
    assert isinstance(z.seslost, tuple)
    assert issubclass(z.seslost[0], ssl.SSLError)
    assert fp1 in str(z.seslost[1])
    assert fp2 in str(z.seslost[1])


def test_default_known_hosts_path(tmp_path, monkeypatch):
    monkeypatch.delenv("SESSION_SSL_KNOWN_HOSTS", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("SESSION_SSL_PIN", "1")
    monkeypatch.delenv("SESSION_SSL_VERIFY", raising=False)

    cert = b"home-default-cert"
    fp = hashlib.sha256(cert).hexdigest()
    z, t, _ = _run_connect(monkeypatch, cert)
    assert z.seslost is False
    assert not t.aborted
    assert z.cert_pinned is True

    expected_kh = tmp_path / ".config" / "tnz" / "known_hosts"
    assert expected_kh.exists()
    assert f"zos.example.com:992 sha256:{fp}" in expected_kh.read_text(
        encoding="utf-8"
    )


def test_append_when_known_hosts_lacks_trailing_newline(
    tmp_path, monkeypatch
):
    kh = tmp_path / "known_hosts"
    other_fp = "0" * 64
    kh.write_text(
        f"other.example.com:992 sha256:{other_fp}", encoding="utf-8"
    )

    monkeypatch.setenv("SESSION_SSL_KNOWN_HOSTS", str(kh))
    monkeypatch.setenv("SESSION_SSL_PIN", "1")
    monkeypatch.delenv("SESSION_SSL_VERIFY", raising=False)

    cert = b"new-host-cert"
    fp = hashlib.sha256(cert).hexdigest()
    z, t, _ = _run_connect(monkeypatch, cert)
    assert z.seslost is False
    assert not t.aborted

    lines = kh.read_text(encoding="utf-8").splitlines()
    assert lines == [
        f"other.example.com:992 sha256:{other_fp}",
        f"zos.example.com:992 sha256:{fp}",
    ]


def test_start_tls_tofu_saves_fingerprint(tmp_path, monkeypatch):
    kh = tmp_path / "known_hosts"
    cert = b"starttls-tofu-cert"
    fp = hashlib.sha256(cert).hexdigest()

    monkeypatch.setenv("SESSION_SSL_KNOWN_HOSTS", str(kh))
    monkeypatch.setenv("SESSION_SSL_PIN", "1")
    monkeypatch.delenv("SESSION_SSL_VERIFY", raising=False)

    loop = asyncio.new_event_loop()
    plain_transport = _FakeTLSTransport(
        None, peername=("zos.example.com", 23)
    )
    tls_transport = _FakeTLSTransport(
        cert, peername=("zos.example.com", 23)
    )

    async def fake_start_tls(transport, protocol, context,
                             server_hostname=None):
        return tls_transport

    monkeypatch.setattr(loop, "start_tls", fake_start_tls)
    monkeypatch.setattr(asyncio, "get_event_loop", lambda: loop)

    z = tnz.Tnz()
    z._Tnz__host = "zos.example.com"
    z._Tnz__port = 23
    z._transport = plain_transport
    z._event = asyncio.Event()
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    try:
        loop.run_until_complete(z._Tnz__start_tls(ctx))
    finally:
        loop.close()

    assert not tls_transport.aborted
    assert z.cert_pinned is True
    assert f"zos.example.com:23 sha256:{fp}" in kh.read_text(
        encoding="utf-8"
    )
