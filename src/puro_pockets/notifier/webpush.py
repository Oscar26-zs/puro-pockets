"""Envío Web Push: firma VAPID (RFC 8292), cifrado del mensaje (RFC 8291, aes128gcm) y POST.

- El cifrado lo hace `http_ece` (la biblioteca de Mozilla que usa también `pywebpush`): solo el
  celular, con su clave privada, puede leer el mensaje. Google y Apple lo transportan cerrado.
- La firma VAPID (JWT ES256 con `pyjwt`) prueba que el mensaje viene de este servidor: sin la
  clave privada nadie puede usar la suscripción, aunque conozca su URL.
- Claves VAPID en el formato habitual: privada = escalar P-256 de 32 bytes en base64url; pública =
  punto sin comprimir de 65 bytes en base64url (la que recibe el navegador).
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit

import http_ece
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from puro_pockets.domain.notifications import (
    Message,
    Subscription,
    allowed_endpoint,
    b64url_decode,
    b64url_encode,
)

MAX_PAYLOAD = 3000  # los servicios aceptan ~4 KB cifrados; el mensaje es mucho menor
JWT_LIFETIME = 12 * 3600  # máximo permitido: 24 h


class InvalidVapidKeys(ValueError):
    """Las claves VAPID de la configuración no son válidas o no forman pareja."""


class PushResult(StrEnum):
    SENT = "enviado"
    GONE = "vencida"  # 404/410: el celular quitó el permiso o desinstaló; se borra
    RETRY = "reintentar"  # 429/5xx o red: se reintenta más tarde
    REJECTED = "rechazado"  # 400/403/413: no tiene arreglo reintentando


@dataclass(frozen=True)
class VapidKeys:
    private_key: ec.EllipticCurvePrivateKey
    public_key: str  # base64url, para el navegador (applicationServerKey)

    @classmethod
    def from_strings(cls, private_b64: str, public_b64: str) -> VapidKeys:
        try:
            raw = b64url_decode(private_b64.strip())
            if len(raw) != 32:
                raise ValueError
            private = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
        except ValueError as exc:
            raise InvalidVapidKeys("PUSH_VAPID_PRIVATE_KEY no es una clave P-256 válida.") from exc
        derived = public_key_b64(private)
        if derived != public_b64.strip().rstrip("="):
            raise InvalidVapidKeys("PUSH_VAPID_PUBLIC_KEY no corresponde a PUSH_VAPID_PRIVATE_KEY.")
        return cls(private, derived)


def public_key_b64(private: ec.EllipticCurvePrivateKey) -> str:
    point = private.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return b64url_encode(point)


def generate_vapid_keys() -> tuple[str, str]:
    """(privada, pública) en base64url. Para scripts/generate_vapid_keys.py."""
    private = ec.generate_private_key(ec.SECP256R1())
    scalar = private.private_numbers().private_value.to_bytes(32, "big")
    return b64url_encode(scalar), public_key_b64(private)


def vapid_header(keys: VapidKeys, endpoint: str, subject: str, now: float | None = None) -> str:
    parts = urlsplit(endpoint)
    issued = int(now if now is not None else time.time())
    token = jwt.encode(
        {"aud": f"{parts.scheme}://{parts.netloc}", "exp": issued + JWT_LIFETIME, "sub": subject},
        keys.private_key,
        algorithm="ES256",
    )
    return f"vapid t={token}, k={keys.public_key}"


def encrypt(payload: bytes, subscription: Subscription) -> bytes:
    """Cifra para un celular (RFC 8291). Clave efímera y sal nuevas en cada mensaje."""
    return http_ece.encrypt(
        payload,
        salt=os.urandom(16),
        private_key=ec.generate_private_key(ec.SECP256R1()),
        dh=b64url_decode(subscription.p256dh),
        auth_secret=b64url_decode(subscription.auth),
        version="aes128gcm",
    )


def payload_for(message: Message) -> bytes:
    data = {"title": message.title, "body": message.body, "url": message.url}
    if message.tag:
        data["tag"] = message.tag
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_PAYLOAD:
        raise ValueError("El mensaje es demasiado largo para una notificación.")
    return raw


# (url, cuerpo, cabeceras, timeout) → código HTTP. Inyectable en las pruebas.
Transport = Callable[[str, bytes, dict[str, str], float], int]


def urllib_transport(url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - URL validada
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


class WebPushSender:
    def __init__(
        self,
        keys: VapidKeys,
        subject: str,
        ttl_seconds: int = 86_400,
        transport: Transport = urllib_transport,
        timeout: float = 10.0,
    ) -> None:
        self._keys = keys
        self._subject = subject
        self._ttl = ttl_seconds
        self._transport = transport
        self._timeout = timeout

    def send(self, subscription: Subscription, message: Message) -> PushResult:
        if not allowed_endpoint(subscription.endpoint):  # defensa: nunca a otros sitios
            return PushResult.REJECTED
        body = encrypt(payload_for(message), subscription)
        headers = {
            "Authorization": vapid_header(self._keys, subscription.endpoint, self._subject),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(self._ttl),
            "Urgency": "normal",
        }
        try:
            status = self._transport(subscription.endpoint, body, headers, self._timeout)
        except (OSError, TimeoutError):
            return PushResult.RETRY
        if 200 <= status < 300:
            return PushResult.SENT
        if status in (404, 410):
            return PushResult.GONE
        if status == 429 or status >= 500:
            return PushResult.RETRY
        return PushResult.REJECTED
