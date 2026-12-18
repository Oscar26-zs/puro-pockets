"""Plantillas de BAC (RN-60): compra con tarjeta y transferencia SINPE (debitada o acreditada).

Las reconoce exactamente una plantilla o ninguna. Funciones puras: reciben el texto y devuelven el
aviso o None ("formato no reconocido"). El nombre del titular nunca se lee ni se guarda.
"""

from __future__ import annotations

import re

from puro_pockets.domain.bank_notices.model import Bank, NoticeType, ParsedNotice, clip
from puro_pockets.domain.bank_notices.text import (
    clock,
    cr_datetime,
    currency_of,
    decimal_text,
    fold,
    labeled,
    month_number,
    to_minor,
)
from puro_pockets.domain.money import Currency

_SINPE_REF = re.compile(r"n[uú]mero de referencia\s+([A-Za-z0-9]+)", re.I)
_SINPE_IBAN = re.compile(
    r"cuenta IBAN\s+([A-Za-z]{2}[0-9A-Za-z*]*?)([0-9]{4})(?![0-9A-Za-z*])", re.I
)
_SINPE_AMOUNT = re.compile(r"monto de\s+([0-9][0-9.,]*)\s+(colones|d[oó]lares)", re.I)
_SINPE_WHEN = re.compile(
    r"(\d{2})/(\d{2})/(\d{4})\s+(\d{1,2}):(\d{2}):(\d{2})\s*([ap])\.?\s?m\.?", re.I
)
_SINPE_CONCEPT = re.compile(r"por concepto de\s+(.*?)\s*D[ií]a y hora", re.I)
_CARD = re.compile(r"\b(MASTER(?:CARD)?|VISA|AMEX)\b[\s:]*\**\s*(\d{4})\b", re.I)
# Formato real (2026-12-16): "MASTER:" sola y el número enmascarado en la línea siguiente
_CARD_LABEL = re.compile(r"^(MASTER(?:CARD)?|VISA|AMEX)\s*:?$", re.I)
_CARD_NUMBER = re.compile(r"^\**\s*(\d{4})$")
_AMOUNT = re.compile(r"(CRC|USD)\s*([0-9][0-9.,]*)", re.I)
_WHEN = re.compile(
    r"([A-Za-zñÑ]{3,10})\.?\s+(\d{1,2}),?\s+(\d{4}),?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?"
    r"\s*([ap]\.?\s?m\.?)?",
    re.I,
)


def parse_bac(text: str) -> ParsedNotice | None:
    flat = " ".join(text.split())
    if re.search(r"transferencia SINPE", flat, re.I):
        return _sinpe(flat)
    return _purchase(text.split("\n"))


def _sinpe(flat: str) -> ParsedNotice | None:
    credit = re.search(r"se acredit[oó]", flat, re.I) is not None
    debit = re.search(r"debitando su cuenta|se debit[oó]", flat, re.I) is not None
    if credit == debit:  # ninguna o las dos: no es una plantilla conocida
        return None
    ref = _SINPE_REF.search(flat)
    iban = _SINPE_IBAN.search(flat)
    amount = _SINPE_AMOUNT.search(flat)
    when = _SINPE_WHEN.search(flat)
    if not (ref and iban and amount and when):
        return None
    currency = currency_of(amount.group(2))
    number = decimal_text(amount.group(1), decimal_comma=False)
    day, month, year, hour, minute, second, ampm = when.groups()
    moment = cr_datetime(
        int(year), int(month), int(day), clock(int(hour), int(minute), int(second), ampm)
    )
    if currency is None or number is None or moment is None:
        return None
    minor = to_minor(currency, number)
    if minor is None:
        return None
    concept = None
    if credit:
        found = _SINPE_CONCEPT.search(flat)
        concept = clip(found.group(1).rstrip(". ")) if found else None
    return ParsedNotice(
        bank=Bank.BAC,
        type=NoticeType.SINPE_CREDITO if credit else NoticeType.SINPE_DEBITO,
        occurred_at=moment,
        currency=currency,
        amount=minor,
        last4=iban.group(2),
        description=concept,
        reference=ref.group(1),
    )


def _purchase(lines: list[str]) -> ParsedNotice | None:
    merchant = labeled(lines, "Comercio")
    when = labeled(lines, "Fecha")
    auth = labeled(lines, "Autorización")
    kind = labeled(lines, "Tipo de Transacción")
    amount_text = labeled(lines, "Monto")
    if not (merchant and when and auth and kind and amount_text):
        return None
    if "compra" not in fold(kind):
        return None  # retiros, avances y demás no están en RN-60
    last4 = _card_last4(lines)
    amount = _AMOUNT.search(amount_text)
    moment_match = _WHEN.search(when)
    month = month_number(moment_match.group(1)) if moment_match else None
    if not (last4 and amount and moment_match and month):
        return None
    currency = Currency(amount.group(1).upper())
    number = decimal_text(amount.group(2), decimal_comma=False)
    minor = to_minor(currency, number) if number is not None else None
    _, day, year, hour, minute, second, ampm = moment_match.groups()
    moment = cr_datetime(
        int(year), month, int(day), clock(int(hour), int(minute), int(second or 0), ampm)
    )
    digits = re.fullmatch(r"[0-9]{3,12}", auth.strip())
    if minor is None or moment is None or not digits:
        return None
    reference = (labeled(lines, "Referencia") or "").strip()
    return ParsedNotice(
        bank=Bank.BAC,
        type=NoticeType.COMPRA,
        occurred_at=moment,
        currency=currency,
        amount=minor,
        last4=last4,
        merchant=clip(merchant),
        authorization=auth.strip(),
        reference=reference or None,
    )


def _card_last4(lines: list[str]) -> str | None:
    """Últimos 4 de la tarjeta: "MASTER ****2620" en una línea, o "MASTER:" y en la línea
    siguiente "************2620" (formato real de los avisos de compra)."""
    for i, line in enumerate(lines):
        if _CARD_LABEL.match(line.strip()) and i + 1 < len(lines):
            number = _CARD_NUMBER.match(lines[i + 1].strip())
            if number:
                return number.group(1)
        found = _CARD.search(line)
        if found:
            return found.group(2)
    return None
