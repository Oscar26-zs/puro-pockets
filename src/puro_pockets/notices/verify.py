"""Verificación del correo que entrega el Email Worker (Hito 12, etapa B; RN-61, RN-69).

Orden fijo (plan, decisión 7); el primero que falla corta:

1. HMAC-SHA256 de `"<marca de tiempo>." + cuerpo` con el secreto compartido con el Worker, y la
   marca de tiempo a no más de 5 minutos del reloj del servidor (impide repetir peticiones viejas).
2. Tamaño (≤1 MB) y forma: un correo MIME con exactamente un `From` de una sola dirección.
3. Remitente permitido (`ALLOWED_SENDERS`).
4. DKIM propio: al menos una firma válida con `d=` **igual** al dominio del banco, que firme
   `From` y sin `l=` (una firma con largo de cuerpo permite agregar texto al final). Una firma de
   un tercero (p. ej. el proveedor de correo del banco) no basta.

La antigüedad (paso 5) la decide el dominio (`decide`, RN-61.4): el aviso viejo se guarda como
"requiere atención". Un fallo de 1 a 4 no se guarda: solo se cuenta en el registro (RN-69).

El DNS es inyectable (`dnsfunc`, como en dkimpy): en pruebas se responden llaves generadas.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from datetime import datetime
from email import message_from_bytes, policy
from email.utils import getaddresses
from enum import StrEnum

import dkim
import dkim.util

from puro_pockets.domain.bank_notices.inbound import (
    ALLOWED_SENDERS,
    SIGNING_DOMAINS,
    VerifiedEmail,
    email_from_raw,
)

MAX_BYTES = 1_000_000
MAX_SKEW_SECONDS = 300
TIMESTAMP_HEADER = "x-pp-timestamp"
SIGNATURE_HEADER = "x-pp-signature"

DnsFunc = Callable[..., bytes | None]


class Rejection(StrEnum):
    HMAC = "firma_peticion"
    SIZE = "tamano"
    FORMAT = "forma"
    SENDER = "remitente"
    DKIM = "dkim"


def sign_request(secret: bytes, timestamp: str, body: bytes) -> str:
    """Firma que calcula el Worker (y las pruebas): hex de HMAC-SHA256."""
    return hmac.new(secret, timestamp.encode("ascii") + b"." + body, hashlib.sha256).hexdigest()


def check_request(
    secret: bytes, timestamp: str | None, signature: str | None, body: bytes, now: datetime
) -> bool:
    if not timestamp or not signature or not timestamp.isdigit() or len(timestamp) > 12:
        return False
    if abs(now.timestamp() - int(timestamp)) > MAX_SKEW_SECONDS:
        return False
    expected = sign_request(secret, timestamp, body)
    return hmac.compare_digest(expected, signature.strip().lower())


def _single_sender(raw: bytes) -> bool:
    msg = message_from_bytes(raw, policy=policy.compat32)
    froms = msg.get_all("From") or []
    if len(froms) != 1:
        return False
    addresses = [a for _, a in getaddresses(froms) if a]
    return len(addresses) == 1


def aligned_dkim(raw: bytes, domain: str, dnsfunc: DnsFunc | None = None) -> bool:
    """True si alguna firma DKIM válida es del dominio `domain`, firma From y no usa `l=`."""
    checker = dkim.DKIM(raw)
    msg = message_from_bytes(raw, policy=policy.compat32)
    signatures = msg.get_all("DKIM-Signature") or []
    for idx, header in enumerate(signatures):
        try:
            tags = dkim.util.parse_tag_value("".join(str(header).split()).encode("ascii"))
        except Exception:  # noqa: BLE001 - firma ilegible: se ignora y se prueba la siguiente
            continue
        d = tags.get(b"d", b"").decode("ascii", "replace").strip().lower()
        signed = {h.strip().lower() for h in tags.get(b"h", b"").split(b":")}
        if d != domain or b"from" not in signed or b"l" in tags:
            continue
        try:
            ok = checker.verify(idx=idx, dnsfunc=dnsfunc) if dnsfunc else checker.verify(idx=idx)
        except Exception:  # noqa: BLE001 - dkimpy lanza varios tipos; cualquiera es "no válida"
            ok = False
        if ok:
            return True
    return False


def verify_email(
    raw: bytes, received_at: datetime, dnsfunc: DnsFunc | None = None
) -> VerifiedEmail | Rejection:
    """Pasos 2 a 4 sobre el correo crudo (el 1 lo hace la app con los encabezados)."""
    if len(raw) > MAX_BYTES:
        return Rejection.SIZE
    try:
        if not _single_sender(raw):
            return Rejection.FORMAT
        email = email_from_raw(raw, received_at)
    except Exception:  # noqa: BLE001 - un correo que no se puede leer no es un aviso
        return Rejection.FORMAT
    if email is None or email.bank not in SIGNING_DOMAINS:
        return Rejection.SENDER
    if not aligned_dkim(raw, SIGNING_DOMAINS[email.bank], dnsfunc):
        return Rejection.DKIM
    return email


__all__ = [
    "ALLOWED_SENDERS",
    "MAX_BYTES",
    "Rejection",
    "aligned_dkim",
    "check_request",
    "sign_request",
    "verify_email",
]
