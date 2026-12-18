"""Notificaciones al celular (Web Push): validación de suscripciones y textos de los mensajes.

Lógica pura (sin base ni red). La usan el dashboard (al guardar la suscripción de un celular) y el
servicio `notifier` (al armar y enviar cada mensaje).

- Solo se aceptan direcciones de servicios de push conocidos (Google, Apple, Mozilla, Microsoft):
  el `notifier` hace un POST a esa URL, y aceptar cualquiera permitiría usarlo contra otros sitios.
- Los textos tienen dos modos: **discreto** (por defecto; sin montos ni comercios, porque se leen en
  la pantalla bloqueada) y **con detalle** (`NOTIFY_SHOW_AMOUNTS=true`).
"""

from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from puro_pockets.domain.errors import DomainError
from puro_pockets.domain.money import Currency, format_original

# Servicios de push de los navegadores. Exactos o sufijos (los que empiezan con punto).
PUSH_HOSTS = (
    "fcm.googleapis.com",  # Chrome y Android
    "web.push.apple.com",  # Safari en iPhone, iPad y Mac
    ".push.apple.com",
    "updates.push.services.mozilla.com",  # Firefox
    ".notify.windows.com",  # Edge en Windows
)
MAX_ENDPOINT = 2048
MAX_SUBSCRIPTIONS = 10
_B64URL = re.compile(r"^[A-Za-z0-9_-]+$")


class InvalidSubscription(DomainError):
    """La suscripción que envió el navegador no es válida."""


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def allowed_endpoint(endpoint: str) -> bool:
    """True si la URL es HTTPS, sin usuario ni puerto raro, y de un servicio de push conocido."""
    if not isinstance(endpoint, str) or len(endpoint) > MAX_ENDPOINT:
        return False
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        return False
    return any(host == h or (h.startswith(".") and host.endswith(h)) for h in PUSH_HOSTS)


@dataclass(frozen=True)
class Subscription:
    endpoint: str
    p256dh: str  # clave pública del celular (P-256, 65 bytes), base64url sin relleno
    auth: str  # secreto de autenticación (16 bytes), base64url sin relleno

    @property
    def key(self) -> str:
        """Identificador de la suscripción: SHA-256 de la URL (no se registra la URL)."""
        return endpoint_key(self.endpoint)


def endpoint_key(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()


def parse_subscription(endpoint: object, p256dh: object, auth: object) -> Subscription:
    """Valida lo que manda el navegador (`PushSubscription.toJSON()`)."""
    if not isinstance(endpoint, str) or not allowed_endpoint(endpoint.strip()):
        raise InvalidSubscription("La dirección de notificaciones no es de un servicio conocido.")
    keys = []
    for value, size, name in ((p256dh, 65, "p256dh"), (auth, 16, "auth")):
        text = value.strip().rstrip("=") if isinstance(value, str) else ""
        if not text or not _B64URL.match(text):
            raise InvalidSubscription(f"La clave {name} no es válida.")
        try:
            raw = b64url_decode(text)
        except ValueError as exc:
            raise InvalidSubscription(f"La clave {name} no es válida.") from exc
        if len(raw) != size or (name == "p256dh" and raw[0] != 0x04):
            raise InvalidSubscription(f"La clave {name} no es válida.")
        keys.append(b64url_encode(raw))
    return Subscription(endpoint.strip(), keys[0], keys[1])


# --- Mensajes ---


@dataclass(frozen=True)
class Message:
    title: str
    body: str
    url: str = "/"  # pantalla que abre al tocarla ("/#movimientos", "/#bolsas")
    tag: str | None = None  # misma etiqueta = reemplaza a la anterior en el celular


@dataclass(frozen=True)
class Amount:
    crc: int
    currency: Currency = Currency.CRC
    original: int | None = None  # centavos de dólar si currency es USD

    def text(self) -> str:
        crc = "₡" + f"{self.crc:,}".replace(",", " ")
        if self.currency is Currency.USD and self.original is not None:
            return f"${format_original(Currency.USD, self.original)} ({crc})"
        return crc


@dataclass(frozen=True)
class MovementFacts:
    """Un gasto, ingreso o transferencia recién registrado."""

    kind: str  # expense | income | transfer
    reference: str  # G-n, I-n o T-n
    amount: Amount
    pocket: str | None = None  # gasto: su bolsa; transferencia: origen
    target_pocket: str | None = None  # transferencia: destino
    category: str | None = None
    detail: str | None = None  # descripción o comercio
    extra: bool = False  # ingreso extra pendiente de repartir
    bank: str | None = None  # si vino de un aviso bancario: BAC o BN


@dataclass(frozen=True)
class NoticeFacts:
    """Un aviso bancario que NO se registró solo (necesita al propietario)."""

    reference: str  # N-n
    bank: str
    status: str  # requiere_atencion | posible_salario
    reason: str | None = None
    amount: Amount | None = None
    merchant: str | None = None


REASONS = {
    "formato_no_reconocido": "formato no reconocido",
    "fuente_desconocida": "cuenta o tarjeta no registrada",
    "bolsa_archivada": "la bolsa está archivada",
    "mes_cerrado": "el mes está cerrado",
    "posible_duplicado": "posible duplicado",
    "datos_no_validos": "datos no válidos",
    "demasiado_antiguo": "aviso demasiado antiguo",
    "sin_tipo_de_cambio": "falta el tipo de cambio",
}


def _join(*parts: str | None) -> str:
    return " · ".join(p for p in parts if p)


def movement_message(facts: MovementFacts, show_amounts: bool) -> Message:
    """Mensaje de un movimiento registrado (por un aviso bancario o por Claude)."""
    source = f" ({facts.bank})" if facts.bank else ""
    if facts.kind == "expense":
        title = f"Gasto registrado{source}"
        detail = _join(facts.amount.text(), facts.detail, facts.pocket) if show_amounts else None
    elif facts.kind == "income":
        title = (
            f"Ingreso extra registrado{source}" if facts.extra else f"Ingreso registrado{source}"
        )
        detail = _join(facts.amount.text(), facts.detail) if show_amounts else None
    else:
        title = "Transferencia registrada"
        detail = (
            _join(facts.amount.text(), f"{facts.pocket} → {facts.target_pocket}")
            if show_amounts
            else None
        )
    hint = "Repártelo con Claude." if facts.kind == "income" and facts.extra else None
    body = (
        _join(facts.reference, detail)
        if detail
        else _join(facts.reference, "Abre Pockets para ver el detalle.")
    )
    if hint:
        body = f"{body} {hint}"
    return Message(title=title, body=body, url="/#movimientos", tag=facts.reference)


def notice_message(facts: NoticeFacts, show_amounts: bool) -> Message:
    """Aviso bancario que espera una decisión del propietario."""
    if facts.status == "posible_salario":
        title = f"¿Es tu salario? ({facts.bank})"
        why = "Confírmalo con Claude."
    else:
        title = f"Aviso bancario por revisar ({facts.bank})"
        why = f"{REASONS.get(facts.reason or '', 'requiere revisión')}. Resuélvelo con Claude."
    detail = None
    if show_amounts:
        detail = _join(facts.amount.text() if facts.amount else None, facts.merchant)
    return Message(title=title, body=_join(facts.reference, detail, why), tag=facts.reference)


def overspent_message(pocket: str, available: int, show_amounts: bool) -> Message:
    """Una bolsa quedó en negativo tras un gasto (RN-38)."""
    if show_amounts:
        missing = "₡" + f"{-available:,}".replace(",", " ")
        body = f"{pocket} quedó en negativo por {missing}. Puedes cubrirla con una transferencia."
    else:
        body = f"{pocket} quedó en negativo. Puedes cubrirla con una transferencia."
    return Message(title="Bolsa en negativo", body=body, url="/#bolsas", tag=f"negativo:{pocket}")


def closure_message(month: str) -> Message:
    """El mes terminó y no se ha cerrado (RN-49, RN-51)."""
    return Message(
        title="Cierre de mes pendiente",
        body=f"El mes {month} terminó. Haz el cierre y el salario del mes nuevo con Claude.",
        tag=f"cierre:{month}",
    )


WELCOME = Message(
    title="Notificaciones activadas",
    body="Te avisaremos de los registros nuevos en Puro Pockets.",
    tag="bienvenida",
)
