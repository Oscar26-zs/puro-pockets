"""Firmas DKIM SINTÉTICAS para las pruebas del Hito 12 (etapa B).

Genera llaves RSA en memoria, firma los correos de `notice_samples` como si fuera el banco (o un
tercero) y responde el DNS con un diccionario: nada sale a la red.
"""

from __future__ import annotations

import base64
from functools import cache

import dkim
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

SELECTOR = b"prueba"


@cache
def _key(domain: str) -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _private_pem(domain: str) -> bytes:
    return _key(domain).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )


def _txt(domain: str) -> bytes:
    der = (
        _key(domain)
        .public_key()
        .public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    return b"v=DKIM1; k=rsa; p=" + base64.b64encode(der)


def sign(raw: bytes, domain: str, *, length: bool = False, headers=None) -> bytes:
    """Antepone una firma DKIM de `domain` (relaxed/relaxed) al correo."""
    raw = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    signature = dkim.sign(
        raw,
        SELECTOR,
        domain.encode("ascii"),
        _private_pem(domain),
        canonicalize=(b"relaxed", b"relaxed"),
        include_headers=headers or [b"from", b"to", b"subject", b"date", b"message-id"],
        length=length,
    )
    return signature + raw


def fake_dns(*domains: str):
    """`dnsfunc` de dkimpy que solo conoce las llaves de `domains`."""
    records = {SELECTOR + b"._domainkey." + d.encode("ascii") + b".": _txt(d) for d in domains}

    def lookup(name: bytes, timeout: int = 5) -> bytes | None:
        key = name if name.endswith(b".") else name + b"."
        return records.get(key)

    return lookup
