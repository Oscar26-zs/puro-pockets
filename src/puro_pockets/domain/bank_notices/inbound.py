"""Correo entrante ya reconocido: remitente permitido, banco y texto (RN-60, RN-61.1).

`email_from_raw` NO verifica la firma DKIM (eso lo hace el servicio de recepción sobre el correo
crudo, etapa B): solo lee el correo y exige que el remitente sea de un banco permitido. Un
correo con otro remitente da None y no se guarda (RN-69).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

from puro_pockets.domain.bank_notices.bac import parse_bac
from puro_pockets.domain.bank_notices.bn import parse_bn
from puro_pockets.domain.bank_notices.model import Bank, ParsedNotice
from puro_pockets.domain.bank_notices.text import read_email

# Remitente permitido por banco (RN-61.1) y dominio que debe firmar el DKIM (RN-61.2)
ALLOWED_SENDERS = {
    "notificaciones@baccredomatic.cr": Bank.BAC,  # SINPE
    "notificacionbac@baccredomatic.cr": Bank.BAC,  # compras con tarjeta (visto el 2026-12-16)
    "bncontacto@bncr.fi.cr": Bank.BN,
}
SIGNING_DOMAINS = {Bank.BAC: "baccredomatic.cr", Bank.BN: "bncr.fi.cr"}


@dataclass(frozen=True)
class VerifiedEmail:
    bank: Bank
    message_id: str  # identificador del mensaje (o la huella del correo si no trae)
    raw_sha256: str
    sent_at: datetime | None  # encabezado Date
    received_at: datetime
    text: str


def email_from_raw(raw: bytes, received_at: datetime) -> VerifiedEmail | None:
    content = read_email(raw)
    bank = ALLOWED_SENDERS.get(content.sender)
    if bank is None:
        return None
    digest = hashlib.sha256(raw).hexdigest()
    return VerifiedEmail(
        bank=bank,
        message_id=content.message_id or f"raw:{digest}",
        raw_sha256=digest,
        sent_at=content.sent_at,
        received_at=received_at,
        text=content.text,
    )


def parse_notice(bank: Bank, text: str) -> ParsedNotice | None:
    """Exactamente una plantilla del banco, o None ("formato no reconocido")."""
    return parse_bac(text) if bank is Bank.BAC else parse_bn(text)
