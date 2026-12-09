"""Lectura del correo y utilidades comunes de los parsers (puras).

Nunca se abren enlaces ni se cargan imágenes (el aviso de BN trae un píxel de rastreo): solo se
lee el texto. Se usa `text/plain` si existe y, si no, el texto visible del HTML.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from puro_pockets.domain.money import Currency

CR_ZONE = ZoneInfo("America/Costa_Rica")
MAX_EMAIL_BYTES = 1_000_000

MONTHS = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12,
}  # fmt: skip
_BLOCK = {"p", "br", "div", "tr", "td", "li", "table", "h1", "h2", "h3", "h4", "title", "body"}
_SKIP = {"script", "style", "head"}


@dataclass(frozen=True)
class EmailContent:
    sender: str  # dirección en minúsculas
    sent_at: datetime | None  # encabezado Date, con zona
    message_id: str | None
    text: str  # texto visible, una línea por bloque


class _Visible(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag in _SKIP:
            self._skip += 1
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag in _SKIP and self._skip:
            self._skip -= 1
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):  # noqa: ANN001
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Visible()
    parser.feed(html)
    parser.close()
    return normalize_lines("".join(parser.parts))


def normalize_lines(text: str) -> str:
    lines = (" ".join(line.split()) for line in text.replace("\r", "").split("\n"))
    return "\n".join(line for line in lines if line)


def _body(msg: EmailMessage, subtype: str) -> str | None:
    part = msg.get_body(preferencelist=(subtype,))
    if part is None:
        return None
    try:
        return part.get_content()
    except (LookupError, UnicodeDecodeError):
        return None


def read_email(raw: bytes) -> EmailContent:
    """Encabezados útiles y texto visible de un correo crudo. No verifica nada (eso es DKIM)."""
    msg = message_from_bytes(raw, policy=policy.default)
    assert isinstance(msg, EmailMessage)
    sender = parseaddr(str(msg.get("From", "")))[1].strip().lower()
    sent_at = None
    if msg.get("Date"):
        try:
            sent_at = parsedate_to_datetime(str(msg["Date"]))
            if sent_at.tzinfo is None:
                sent_at = sent_at.replace(tzinfo=UTC)
        except (TypeError, ValueError):
            sent_at = None
    mid = str(msg.get("Message-ID", "")).strip().strip("<>").strip() or None
    plain = _body(msg, "plain")
    text = normalize_lines(plain) if plain and plain.strip() else ""
    if not text:
        html = _body(msg, "html")
        text = html_to_text(html) if html else ""
    return EmailContent(sender, sent_at, mid, text)


def fold(value: str) -> str:
    """Minúsculas y sin tildes, para comparar etiquetas."""
    base = unicodedata.normalize("NFKD", value)
    return "".join(c for c in base if not unicodedata.combining(c)).lower()


def month_number(word: str) -> int | None:
    return MONTHS.get(fold(word).strip(". ")[:3])


def clock(hour: int, minute: int, second: int, ampm: str | None) -> tuple[int, int, int] | None:
    """Hora de 24 h, o de 12 h con a.m./p.m. Devuelve None si no es una hora real."""
    if ampm:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ampm.lower().startswith("p") else 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return None
    return hour, minute, second


def cr_datetime(y: int, mo: int, d: int, time: tuple[int, int, int] | None) -> datetime | None:
    if time is None:
        return None
    try:
        return datetime(y, mo, d, *time, tzinfo=CR_ZONE)
    except ValueError:
        return None


def to_minor(currency: Currency, number: Decimal) -> int | None:
    """CRC: colones enteros (redondeo half-up si trae céntimos). USD: centavos exactos."""
    if number <= 0:
        return None
    if currency is Currency.CRC:
        return int(number.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    cents = (number * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(cents)


def decimal_text(text: str, decimal_comma: bool) -> Decimal | None:
    """'1,200.00' (punto decimal) o '1172,60' (coma decimal) → Decimal exacto, nunca float."""
    raw = text.strip()
    if decimal_comma:
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def currency_of(word: str) -> Currency | None:
    key = fold(word).strip()
    if key in ("crc", "colones", "colon", "¢"):
        return Currency.CRC
    if key in ("usd", "dolares", "dolar", "us$", "$"):
        return Currency.USD
    return None


def labeled(lines: list[str], label: str) -> str | None:
    """Valor de una etiqueta: `Etiqueta: valor` en la misma línea o el valor en la línea siguiente.
    Devuelve None si la etiqueta no está; "" si está vacía."""
    key = fold(label).rstrip(":")
    for i, line in enumerate(lines):
        folded = fold(line)
        if folded.rstrip(":").strip() == key:
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            return "" if _looks_like_label(nxt) else nxt.strip()
        if folded.startswith(key + ":"):
            return line.split(":", 1)[1].strip()
    return None


def _looks_like_label(line: str) -> bool:
    return line.strip().endswith(":") and len(line.strip()) <= 40
