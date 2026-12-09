"""Modelo de un aviso leído (RN-60 a RN-62). Montos: colones enteros o centavos."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from puro_pockets.domain.money import Currency

MAX_TEXT = 120  # comercio y concepto (RN-68, RN-73)


class Bank(StrEnum):
    BAC = "BAC"
    BN = "BN"


class NoticeType(StrEnum):
    COMPRA = "compra"
    SINPE_DEBITO = "sinpe_debito"
    SINPE_CREDITO = "sinpe_credito"


class SourceKind(StrEnum):
    IBAN = "iban"
    CARD = "card"


class NoticeStatus(StrEnum):
    REGISTERED = "registrado"
    ATTENTION = "requiere_atencion"
    POSSIBLE_SALARY = "posible_salario"
    DISCARDED = "descartado"


class Reason(StrEnum):
    """Motivos de "requiere atención" (RN-69)."""

    FORMAT = "formato_no_reconocido"
    UNKNOWN_SOURCE = "fuente_desconocida"
    ARCHIVED_POCKET = "bolsa_archivada"
    CLOSED_MONTH = "mes_cerrado"
    POSSIBLE_DUPLICATE = "posible_duplicado"
    INVALID_DATA = "datos_no_validos"
    TOO_OLD = "demasiado_antiguo"
    NO_EXCHANGE_RATE = "sin_tipo_de_cambio"


REASON_TEXT = {
    Reason.FORMAT: "El formato del aviso no se reconoce.",
    Reason.UNKNOWN_SOURCE: "La cuenta o tarjeta no está asignada a una bolsa.",
    Reason.ARCHIVED_POCKET: "La bolsa de la fuente está archivada.",
    Reason.CLOSED_MONTH: "El mes del comprobante está cerrado.",
    Reason.POSSIBLE_DUPLICATE: "Hay un gasto manual igual (monto, fecha y bolsa).",
    Reason.INVALID_DATA: "Los datos del aviso no son válidos.",
    Reason.TOO_OLD: "El aviso es demasiado antiguo (RN-72).",
    Reason.NO_EXCHANGE_RATE: "No hay tipo de cambio del BCCR para la fecha.",
}


@dataclass(frozen=True)
class ParsedNotice:
    """Lo que dice un aviso reconocido. `last4`: de la tarjeta o de la cuenta IBAN."""

    bank: Bank
    type: NoticeType
    occurred_at: datetime  # hora de Costa Rica, con zona
    currency: Currency
    amount: int  # CRC: colones; USD: centavos
    last4: str
    merchant: str | None = None  # compra
    description: str | None = None  # concepto del SINPE acreditado (no confiable, RN-68)
    authorization: str | None = None
    reference: str | None = None

    @property
    def source_kind(self) -> SourceKind:
        return SourceKind.CARD if self.type is NoticeType.COMPRA else SourceKind.IBAN

    @property
    def is_credit(self) -> bool:
        return self.type is NoticeType.SINPE_CREDITO

    def dedupe_key(self) -> str:
        """RN-62: SINPE = banco + tipo + referencia; compra = banco + últimos 4 + autorización +
        fecha + monto (+ referencia si viene)."""
        if self.type is not NoticeType.COMPRA:
            return f"{self.bank.value}|{self.type.value}|{self.reference or ''}"
        parts = [
            self.bank.value,
            self.type.value,
            self.last4,
            self.authorization or "",
            self.occurred_at.date().isoformat(),
            f"{self.currency.value}{self.amount}",
        ]
        if self.reference:
            parts.append(self.reference)
        return "|".join(parts)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clip(value: str | None) -> str | None:
    """Texto normalizado (espacios) y recortado a 120 caracteres; vacío = None."""
    if value is None:
        return None
    text = " ".join(value.split())
    return text[:MAX_TEXT] or None
