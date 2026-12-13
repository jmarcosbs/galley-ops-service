"""Prepare the certificate format expected by PyNFe from ECS PEM secrets."""

from __future__ import annotations

import atexit
import os
import secrets
import tempfile
from functools import lru_cache
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12


@lru_cache(maxsize=1)
def certificate_for_pynfe() -> tuple[str | None, str | None]:
    certificate_pem = os.environ.get("NFCE_CERTIFICATE_PEM")
    private_key_pem = os.environ.get("NFCE_PRIVATE_KEY_PEM")

    if not certificate_pem and not private_key_pem:
        return os.environ.get("CERTIFICATE_LOCATION"), os.environ.get(
            "CERTIFICATE_PASSWORD"
        )
    if not certificate_pem or not private_key_pem:
        raise ValueError("Configure ambos os segredos PEM da NFC-e")

    certificate = x509.load_pem_x509_certificate(certificate_pem.encode("utf-8"))
    private_key = serialization.load_pem_private_key(
        private_key_pem.encode("utf-8"), password=None
    )
    public_format = {
        "encoding": serialization.Encoding.DER,
        "format": serialization.PublicFormat.SubjectPublicKeyInfo,
    }
    if certificate.public_key().public_bytes(**public_format) != private_key.public_key().public_bytes(**public_format):
        raise ValueError("O certificado e a chave privada da NFC-e nao correspondem")

    password = secrets.token_urlsafe(32)
    pfx = pkcs12.serialize_key_and_certificates(
        name=b"galley-ops-nfce",
        key=private_key,
        cert=certificate,
        cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(
            password.encode("utf-8")
        ),
    )
    fd, path = tempfile.mkstemp(prefix="galley-nfce-", suffix=".p12")
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(pfx)
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise
    atexit.register(Path(path).unlink, missing_ok=True)
    return path, password
