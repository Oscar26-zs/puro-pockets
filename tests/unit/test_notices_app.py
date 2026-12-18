"""Entrada HTTP de avisos (Hito 12, etapa B): interruptor, Access, HMAC, DKIM y registro."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from puro_pockets.domain.money import RateRange
from puro_pockets.domain.pockets import Behavior, Pocket
from puro_pockets.notices.app import build_app
from puro_pockets.notices.config import load_notices_settings
from puro_pockets.notices.verify import sign_request
from puro_pockets.services.bank_notices import BankNoticeService
from tests.dkim_kit import fake_dns, sign
from tests.notice_fakes import InMemoryNoticesStore
from tests.notice_samples import bac_purchase, bac_sinpe

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
SENT = datetime(2026, 12, 8, 22, 0, tzinfo=UTC)
SECRET = b"k" * 48
TOKEN = "token-de-access-valido"


class FakeAccess:
    async def verify(self, token: str | None) -> bool:
        return token == TOKEN


@pytest.fixture
def store():
    s = InMemoryNoticesStore([Pocket(1, "Necesidades", Behavior.CONSUMO)])
    s.create_category("Comida", 1)
    return s


@pytest.fixture
def client(store):
    svc = BankNoticeService(
        store, today=lambda: date(2026, 12, 9), rate_range=RateRange(300, 1000), now=lambda: NOW
    )
    import asyncio

    asyncio.run(
        svc.manage_bank_sources(
            "add", "BAC", "card", "2620", "Necesidades", operation_id="op-app-0001"
        )
    )
    app = build_app(
        enabled=True,
        ingest=svc.ingest,
        hmac_secret=SECRET,
        access=FakeAccess(),
        dnsfunc=fake_dns("baccredomatic.cr", "evil.example"),
        now=lambda: NOW,
    )
    return TestClient(app)


def post(client, raw: bytes, *, token=TOKEN, secret=SECRET, when=NOW, signature=None):
    ts = str(int(when.timestamp()))
    headers = {
        "x-pp-timestamp": ts,
        "x-pp-signature": signature or sign_request(secret, ts, raw),
        "content-type": "message/rfc822",
    }
    if token:
        headers["cf-access-jwt-assertion"] = token
    return client.post("/inbound", content=raw, headers=headers)


def test_aviso_autentico_se_registra_una_vez(client, store):
    raw = sign(bac_purchase(SENT), "baccredomatic.cr")
    first = post(client, raw)
    assert first.status_code == 200
    assert first.json()["status"] == "registrado"
    assert first.json()["reference"].startswith("N-")
    again = post(client, raw)
    assert again.status_code == 200 and again.json()["status"] == "duplicado"
    assert len(store.notices) == 1


def test_respuesta_sin_montos_ni_comercio(client):
    raw = sign(bac_purchase(SENT), "baccredomatic.cr")
    body = post(client, raw).text
    assert "1200" not in body and "1,200" not in body and "TIENDA" not in body


def test_sin_access_403_y_no_guarda(client, store):
    raw = sign(bac_purchase(SENT), "baccredomatic.cr")
    assert post(client, raw, token=None).status_code == 403
    assert post(client, raw, token="otro").status_code == 403
    assert store.notices == []


def test_hmac_malo_o_viejo_401(client, store):
    raw = sign(bac_purchase(SENT), "baccredomatic.cr")
    assert post(client, raw, secret=b"z" * 48).status_code == 401
    assert post(client, raw, when=NOW - timedelta(minutes=10)).status_code == 401
    assert post(client, raw, signature="ab" * 32).status_code == 401
    assert store.notices == []


def test_no_autentico_422_se_cuenta_y_no_guarda(client, store, caplog):
    caplog.set_level(logging.WARNING, logger="puro_pockets.notices")
    fake = bac_purchase(SENT).replace(b"notificacionbac@baccredomatic.cr", b"x@evil.example")
    assert post(client, sign(fake, "evil.example")).status_code == 422
    unsigned = bac_sinpe("credito", SENT)
    response = post(client, unsigned)
    assert response.status_code == 422 and "dkim" in response.json()["detail"]
    assert store.notices == []
    assert client.app.state.rejected == {"remitente": 1, "dkim": 1}
    text = caplog.text
    assert "total=2" in text
    assert "57,000" not in text and "3265" not in text and "Pago de prueba" not in text


def test_correo_grande_413(client, store):
    raw = b"x" * 1_000_001
    assert post(client, raw).status_code == 413
    assert store.notices == []


def test_correo_viejo_se_guarda_pero_requiere_atencion(client, store):
    old = sign(bac_purchase(NOW - timedelta(days=9)), "baccredomatic.cr")
    response = post(client, old)
    assert response.status_code == 200
    assert response.json()["status"] == "requiere_atencion"
    assert store.expenses == []


def test_apagado_503_sin_mirar_nada():
    app = build_app(enabled=False, ingest=None, hmac_secret=None, access=None)
    with TestClient(app) as c:
        assert c.post("/inbound", content=b"lo que sea").status_code == 503
        health = c.get("/healthz")
        assert health.status_code == 200 and health.json()["enabled"] is False


def test_health_sin_base_503():
    def broken():
        raise RuntimeError("password=secreto")

    app = build_app(enabled=False, ingest=None, hmac_secret=None, access=None, health=broken)
    response = TestClient(app).get("/healthz")
    assert response.status_code == 503 and "secreto" not in response.text


def test_encendido_exige_secreto_y_access():
    with pytest.raises(ValueError):
        build_app(enabled=True, ingest=None, hmac_secret=SECRET, access=FakeAccess())


# --- Configuración ---

BASE = {"NOTICES_DATABASE_URL": "postgresql+psycopg://pp_notices@db/puro"}


def test_config_apagado_por_defecto():
    settings = load_notices_settings(BASE)
    assert settings.enabled is False and settings.hmac_secret is None


def test_config_encendido_exige_secreto_largo_y_access():
    from puro_pockets.config import ConfigError

    on = {**BASE, "BANK_NOTICES_ENABLED": "true"}
    with pytest.raises(ConfigError):
        load_notices_settings(on)
    with pytest.raises(ConfigError):
        load_notices_settings({**on, "NOTICES_HMAC_SECRET": "corto"})
    with pytest.raises(ConfigError):
        load_notices_settings({**on, "NOTICES_HMAC_SECRET": "a" * 40})
    with pytest.raises(ConfigError):
        load_notices_settings(
            {
                **on,
                "NOTICES_HMAC_SECRET": "a" * 40,
                "CF_ACCESS_TEAM_DOMAIN": "https://equipo.cloudflareaccess.com",
                "NOTICES_CF_ACCESS_AUD": "aud",
            }
        )
    ok = load_notices_settings(
        {
            **on,
            "NOTICES_HMAC_SECRET": "a" * 40,
            "CF_ACCESS_TEAM_DOMAIN": "equipo.cloudflareaccess.com",
            "NOTICES_CF_ACCESS_AUD": "aud",
        }
    )
    assert ok.enabled and ok.access_audience == "aud"


def test_config_sin_url_propia_no_usa_la_del_propietario():
    from puro_pockets.config import ConfigError

    with pytest.raises(ConfigError):
        load_notices_settings({"DATABASE_URL": "postgresql+psycopg://owner@db/puro"})
