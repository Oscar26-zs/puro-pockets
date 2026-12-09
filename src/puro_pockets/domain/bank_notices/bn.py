"""Plantilla de BN (RN-60): compra con tarjeta (`Voucher Digital`).

En el texto plano cada valor va en la línea siguiente a su etiqueta. La frase del primer
párrafo trae espacios faltantes y no se usa. Las transferencias de BN llegan solo por SMS: no
hay plantilla.
"""

from __future__ import annotations

import re

from puro_pockets.domain.bank_notices.model import Bank, NoticeType, ParsedNotice, clip
from puro_pockets.domain.bank_notices.text import (
    clock,
    cr_datetime,
    decimal_text,
    labeled,
    month_number,
    to_minor,
)
from puro_pockets.domain.money import Currency

_WHEN = re.compile(
    r"^([A-Za-zñÑ]{3,10})\.?\s+(\d{1,2}),?\s+(\d{4})\s*-\s*(\d{1,2}):(\d{2})\s*([ap]\.?\s?m\.?)$",
    re.I,
)
_CARD = re.compile(r"^(VISA|MASTER(?:CARD)?|AMEX)\s*\*+\s*(\d{4})$", re.I)
_TOTAL = re.compile(r"^(CRC|USD)\s*([0-9][0-9.,]*)$", re.I)


def parse_bn(text: str) -> ParsedNotice | None:
    lines = text.split("\n")
    when_index = next((i for i, line in enumerate(lines) if _WHEN.match(line)), None)
    if when_index is None or when_index == 0 or when_index + 1 >= len(lines):
        return None
    when = _WHEN.match(lines[when_index])
    card = _CARD.match(lines[when_index + 1])
    auth = labeled(lines, "NRO. AUT")
    total = labeled(lines, "TOTAL")
    if not (when and card and auth and total):
        return None
    amount = _TOTAL.match(total)
    month = month_number(when.group(1))
    if not (amount and month and re.fullmatch(r"[0-9]{3,12}", auth)):
        return None
    currency = Currency(amount.group(1).upper())
    # BN usa coma decimal ("CRC 1172,60"); sin coma, un punto es el decimal (USD 10.50)
    raw = amount.group(2)
    number = decimal_text(raw, decimal_comma="," in raw)
    minor = to_minor(currency, number) if number is not None else None
    _, day, year, hour, minute, ampm = when.groups()
    moment = cr_datetime(int(year), month, int(day), clock(int(hour), int(minute), 0, ampm))
    if minor is None or moment is None:
        return None
    return ParsedNotice(
        bank=Bank.BN,
        type=NoticeType.COMPRA,
        occurred_at=moment,
        currency=currency,
        amount=minor,
        last4=card.group(2),
        merchant=clip(lines[when_index - 1]),
        authorization=auth,
        reference=(labeled(lines, "REF") or "").strip() or None,
    )
