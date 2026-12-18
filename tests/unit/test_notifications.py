"""Notificaciones al celular: validación de suscripciones, textos y emisor Web Push (sin red).

El cifrado se comprueba de ida y vuelta: se cifra para un "celular" de prueba y se descifra con su
clave privada, como haría el navegador. La firma VAPID se verifica con la clave pública.
"""

import json
import os

import http_ece
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from puro_pockets.config import ConfigError
from puro_pockets.domain.money import Currency
from puro_pockets.domain.notifications import (
    Amount,
    InvalidSubscription,
    Message,
    MovementFacts,
    NoticeFacts,
    Subscription,
    allowed_endpoint,
    b64url_encode,
    closure_message,
    movement_message,
    notice_message,
    overspent_message,
    parse_subscription,
)
from puro_pockets.notifier.config import load_notifier_settings
from puro_pockets.notifier.webpush import (
    InvalidVapidKeys,
    PushResult,
    VapidKeys,
    WebPushSender,
    encrypt,
    generate_vapid_keys,
    payload_for,
    vapid_header,
)

FCM = "https://fcm.googleapis.com/fcm/send/abc123"
APPLE = "https://web.push.apple.com/QGxkZXZpY2U"


def phone():
    """Un 'celular' de prueba: su clave privada, su suscripción y su secreto."""
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth = os.urandom(16)
    return private, Subscription(FCM, b64url_encode(public), b64url_encode(auth)), auth


# --- Direcciones permitidas (evita que el notifier haga POST a cualquier sitio) ---


@pytest.mark.parametrize(
    "url",
    [
        FCM,
        APPLE,
        "https://api.push.apple.com/x",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
    ],
)
def test_servicios_de_push_conocidos(url):
    assert allowed_endpoint(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://fcm.googleapis.com/fcm/send/abc",  # sin HTTPS
        "https://evil.example/fcm.googleapis.com",
        "https://fcm.googleapis.com.evil.example/x",
        "https://evilpush.apple.com.example/x",
        "https://user:pass@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "https://127.0.0.1/x",
        "https://localhost/x",
        "https://db:5432/x",
        "https://fcm.googleapis.com/" + "a" * 2100,
        "no es una url",
        "",
    ],
)
def test_otras_direcciones_se_rechazan(url):
    assert not allowed_endpoint(url)


def test_suscripcion_valida_y_normalizada():
    _, sub, _ = phone()
    parsed = parse_subscription(f" {sub.endpoint} ", sub.p256dh + "=", sub.auth)
    assert parsed == sub
    assert len(parsed.key) == 64 and parsed.key != parsed.endpoint


@pytest.mark.parametrize(
    "p256dh, auth",
    [
        ("corta", "AAAAAAAAAAAAAAAAAAAAAA"),
        (b64url_encode(b"\x05" + b"a" * 64), "AAAAAAAAAAAAAAAAAAAAAA"),  # no empieza con 0x04
        (b64url_encode(b"\x04" + b"a" * 64), "AAAA"),  # auth de 3 bytes
        (b64url_encode(b"\x04" + b"a" * 64), "no/es+base64url"),
        (None, None),
    ],
)
def test_claves_invalidas(p256dh, auth):
    with pytest.raises(InvalidSubscription):
        parse_subscription(FCM, p256dh, auth)


def test_direccion_no_permitida_en_la_suscripcion():
    _, sub, _ = phone()
    with pytest.raises(InvalidSubscription, match="servicio conocido"):
        parse_subscription("https://evil.example/push", sub.p256dh, sub.auth)


# --- Textos: discreto por defecto, con detalle si se pide ---

GASTO_AVISO = MovementFacts(
    kind="expense",
    reference="G-245",
    amount=Amount(12_500),
    pocket="Necesidades",
    detail="AUTO MERCADO",
    bank="BAC",
)


def test_gasto_de_aviso_discreto_no_muestra_monto_ni_comercio():
    message = movement_message(GASTO_AVISO, show_amounts=False)
    assert message.title == "Gasto registrado (BAC)"
    assert "G-245" in message.body
    assert "12" not in message.body and "AUTO" not in message.body
    assert message.url == "/#movimientos"


def test_gasto_de_aviso_con_detalle():
    message = movement_message(GASTO_AVISO, show_amounts=True)
    assert message.body == "G-245 · ₡12 500 · AUTO MERCADO · Necesidades"


def test_monto_en_dolares_con_su_equivalente():
    amount = Amount(5_250, Currency.USD, 1_050)
    assert amount.text() == "$10.50 (₡5 250)"


def test_ingreso_extra_pide_repartirlo():
    facts = MovementFacts(kind="income", reference="I-9", amount=Amount(80_000), extra=True)
    message = movement_message(facts, show_amounts=False)
    assert message.title == "Ingreso extra registrado"
    assert "Repártelo con Claude." in message.body


def test_transferencia_con_detalle():
    facts = MovementFacts(
        kind="transfer",
        reference="T-3",
        amount=Amount(10_000),
        pocket="Gustos",
        target_pocket="Necesidades",
    )
    assert movement_message(facts, True).body == "T-3 · ₡10 000 · Gustos → Necesidades"


def test_aviso_por_revisar_y_posible_salario():
    revisar = NoticeFacts("N-4", "BN", "requiere_atencion", "fuente_desconocida", Amount(9_000))
    message = notice_message(revisar, show_amounts=False)
    assert message.title == "Aviso bancario por revisar (BN)"
    assert "cuenta o tarjeta no registrada" in message.body and "9" not in message.body
    salario = notice_message(NoticeFacts("N-5", "BAC", "posible_salario"), show_amounts=False)
    assert salario.title == "¿Es tu salario? (BAC)"


def test_bolsa_en_negativo_y_cierre():
    assert "por ₡3 200" in overspent_message("Gustos", -3_200, True).body
    assert "₡" not in overspent_message("Gustos", -3_200, False).body
    assert overspent_message("Gustos", -1, False).url == "/#bolsas"
    assert "2026-11" in closure_message("2026-11").body


# --- Emisor Web Push ---


def test_cifrado_de_ida_y_vuelta_y_distinto_cada_vez():
    private, sub, auth = phone()
    payload = payload_for(Message("Gasto registrado", "G-1"))
    first, second = encrypt(payload, sub), encrypt(payload, sub)
    assert first != second  # clave efímera y sal nuevas
    for body in (first, second):
        clear = http_ece.decrypt(body, private_key=private, auth_secret=auth, version="aes128gcm")
        assert json.loads(clear) == {"title": "Gasto registrado", "body": "G-1", "url": "/"}


def test_firma_vapid_para_el_servicio_de_push():
    private, public = generate_vapid_keys()
    keys = VapidKeys.from_strings(private, public)
    header = vapid_header(keys, FCM, "https://dash.example", now=1_000)
    token = header.split("t=")[1].split(",")[0]
    assert header.endswith(f"k={public}")
    claims = jwt.decode(
        token,
        keys.private_key.public_key(),
        algorithms=["ES256"],
        audience="https://fcm.googleapis.com",
        options={"verify_exp": False},
    )
    assert claims == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1_000 + 12 * 3600,
        "sub": "https://dash.example",
    }


def test_claves_vapid_que_no_forman_pareja():
    private, _ = generate_vapid_keys()
    _, other_public = generate_vapid_keys()
    with pytest.raises(InvalidVapidKeys):
        VapidKeys.from_strings(private, other_public)
    with pytest.raises(InvalidVapidKeys):
        VapidKeys.from_strings("corta", other_public)


def _sender(status=201, error=None):
    calls = []

    def transport(url, body, headers, timeout):
        calls.append((url, body, headers))
        if error:
            raise error
        return status

    private, public = generate_vapid_keys()
    return WebPushSender(
        VapidKeys.from_strings(private, public), "https://dash.example", 3600, transport
    ), calls


@pytest.mark.parametrize(
    "status, expected",
    [
        (201, PushResult.SENT),
        (404, PushResult.GONE),
        (410, PushResult.GONE),
        (429, PushResult.RETRY),
        (503, PushResult.RETRY),
        (400, PushResult.REJECTED),
        (403, PushResult.REJECTED),
        (413, PushResult.REJECTED),
    ],
)
def test_respuestas_del_servicio_de_push(status, expected):
    sender, calls = _sender(status)
    _, sub, _ = phone()
    assert sender.send(sub, Message("t", "b")) is expected
    url, body, headers = calls[0]
    assert url == FCM
    assert headers["Content-Encoding"] == "aes128gcm" and headers["TTL"] == "3600"
    assert headers["Authorization"].startswith("vapid t=")
    assert isinstance(body, bytes) and b'"title"' not in body  # va cifrado, no en claro


def test_error_de_red_se_reintenta():
    sender, _ = _sender(error=TimeoutError())
    _, sub, _ = phone()
    assert sender.send(sub, Message("t", "b")) is PushResult.RETRY


def test_nunca_envia_a_una_direccion_no_permitida():
    sender, calls = _sender()
    _, sub, _ = phone()
    evil = Subscription("https://evil.example/x", sub.p256dh, sub.auth)
    assert sender.send(evil, Message("t", "b")) is PushResult.REJECTED
    assert calls == []


def test_mensaje_demasiado_largo():
    with pytest.raises(ValueError):
        payload_for(Message("t", "x" * 4000))


# --- Configuración del notifier ---


def _env(**extra):
    private, public = generate_vapid_keys()
    env = {
        "NOTIFIER_DATABASE_URL": "postgresql+psycopg://puro_notifier:x@db:5432/pp",
        "PUSH_VAPID_PRIVATE_KEY": private,
        "PUSH_VAPID_PUBLIC_KEY": public,
        "DASHBOARD_PUBLIC_HOSTNAME": "dash.puropockets.space",
    }
    env.update(extra)
    return env


def test_configuracion_por_defecto_discreta():
    settings = load_notifier_settings(_env())
    assert settings.subject == "https://dash.puropockets.space"
    assert settings.show_amounts is False and settings.manual_movements is False
    assert settings.poll_seconds == 5 and settings.ttl_seconds == 86_400


@pytest.mark.parametrize(
    "extra, match",
    [
        ({"NOTIFIER_DATABASE_URL": ""}, "NOTIFIER_DATABASE_URL"),
        ({"PUSH_VAPID_PRIVATE_KEY": ""}, "PUSH_VAPID_PRIVATE_KEY"),
        ({"PUSH_VAPID_PUBLIC_KEY": "AAAA"}, "no corresponde"),
        ({"PUSH_VAPID_SUBJECT": "ftp://x"}, "https:// o mailto:"),
        ({"DASHBOARD_PUBLIC_HOSTNAME": ""}, "PUSH_VAPID_SUBJECT"),
        ({"NOTIFIER_POLL_SECONDS": "0"}, "entre 1 y 300"),
    ],
)
def test_configuracion_invalida(extra, match):
    with pytest.raises(ConfigError, match=match):
        load_notifier_settings(_env(**extra))


def test_los_errores_de_configuracion_no_muestran_la_clave():
    env = _env()
    private = env["PUSH_VAPID_PRIVATE_KEY"]
    _, other = generate_vapid_keys()
    with pytest.raises(ConfigError) as error:
        load_notifier_settings({**env, "PUSH_VAPID_PUBLIC_KEY": other})
    assert private not in str(error.value) and other not in str(error.value)
