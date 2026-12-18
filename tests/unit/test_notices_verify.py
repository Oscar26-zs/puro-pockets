"""Verificación del correo entrante (Hito 12, etapa B; RN-61, RN-69). Todo sintético."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from puro_pockets.domain.bank_notices.model import Bank
from puro_pockets.notices.verify import (
    MAX_BYTES,
    Rejection,
    aligned_dkim,
    check_request,
    sign_request,
    verify_email,
)
from tests.dkim_kit import fake_dns, sign
from tests.notice_samples import bac_purchase, bac_sinpe, bn_purchase

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
SENT = datetime(2026, 12, 8, 22, 0, tzinfo=UTC)
SECRET = b"s" * 48
DNS = fake_dns("baccredomatic.cr", "bncr.fi.cr", "amazonses.com", "evil.example")


# --- Paso 1: firma de la petición ---


def test_firma_de_peticion_valida():
    ts = str(int(NOW.timestamp()))
    assert check_request(SECRET, ts, sign_request(SECRET, ts, b"cuerpo"), b"cuerpo", NOW)


def test_firma_de_peticion_mala_otro_secreto_o_cuerpo_cambiado():
    ts = str(int(NOW.timestamp()))
    good = sign_request(SECRET, ts, b"cuerpo")
    assert not check_request(SECRET, ts, good, b"cuerpo!", NOW)
    assert not check_request(b"x" * 48, ts, good, b"cuerpo", NOW)
    assert not check_request(SECRET, ts, "00" * 32, b"cuerpo", NOW)


def test_firma_de_peticion_vieja_futura_o_sin_encabezados():
    old = str(int((NOW - timedelta(minutes=6)).timestamp()))
    future = str(int((NOW + timedelta(minutes=6)).timestamp()))
    assert not check_request(SECRET, old, sign_request(SECRET, old, b"c"), b"c", NOW)
    assert not check_request(SECRET, future, sign_request(SECRET, future, b"c"), b"c", NOW)
    assert not check_request(SECRET, None, "abc", b"c", NOW)
    assert not check_request(SECRET, "12a", "abc", b"c", NOW)
    edge = str(int((NOW - timedelta(minutes=4)).timestamp()))
    assert check_request(SECRET, edge, sign_request(SECRET, edge, b"c"), b"c", NOW)


# --- Pasos 2 a 4 ---


def test_correo_del_banco_firmado_por_el_banco_pasa():
    for raw, bank, domain in (
        (bac_purchase(SENT), Bank.BAC, "baccredomatic.cr"),
        (bac_sinpe("credito", SENT), Bank.BAC, "baccredomatic.cr"),
        (bn_purchase(SENT), Bank.BN, "bncr.fi.cr"),
    ):
        result = verify_email(sign(raw, domain), NOW, DNS)
        assert not isinstance(result, Rejection), result
        assert result.bank is bank
        assert result.received_at == NOW


def test_remitente_falso_aunque_firme_su_propio_dominio():
    raw = bac_purchase(SENT).replace(b"notificacionbac@baccredomatic.cr", b"avisos@evil.example")
    assert verify_email(sign(raw, "evil.example"), NOW, DNS) is Rejection.SENDER


def test_remitente_del_banco_firmado_por_otro_dominio():
    raw = bac_purchase(SENT)
    assert verify_email(sign(raw, "evil.example"), NOW, DNS) is Rejection.DKIM


def test_solo_firma_de_tercero_no_basta():
    raw = bn_purchase(SENT)
    assert verify_email(sign(raw, "amazonses.com"), NOW, DNS) is Rejection.DKIM


def test_firma_de_tercero_mas_la_del_banco_pasa():
    raw = sign(sign(bn_purchase(SENT), "bncr.fi.cr"), "amazonses.com")
    assert not isinstance(verify_email(raw, NOW, DNS), Rejection)


def test_sin_firma():
    assert verify_email(bac_purchase(SENT), NOW, DNS) is Rejection.DKIM


def test_cuerpo_alterado_despues_de_firmar():
    raw = sign(bac_purchase(SENT), "baccredomatic.cr")
    tampered = raw.replace(b"TIENDA EJEMPLO", b"TIENDA EJEMPLA")
    assert tampered != raw
    assert verify_email(tampered, NOW, DNS) is Rejection.DKIM


def test_encabezado_from_cambiado_despues_de_firmar():
    raw = sign(bn_purchase(SENT), "bncr.fi.cr")
    tampered = raw.replace(b"BN Contacto Digital", b"BN Contacto Digitul")
    assert verify_email(tampered, NOW, DNS) is Rejection.DKIM


def test_llave_desconocida_en_el_dns():
    raw = sign(bac_purchase(SENT), "baccredomatic.cr")
    assert verify_email(raw, NOW, fake_dns("bncr.fi.cr")) is Rejection.DKIM


def test_firma_con_largo_de_cuerpo_se_ignora():
    raw = sign(bac_purchase(SENT), "baccredomatic.cr", length=True)
    assert not aligned_dkim(raw, "baccredomatic.cr", DNS)


def test_firma_que_no_cubre_from_se_ignora_sin_consultar_dns():
    asked = []

    def dns(name, timeout=5):
        asked.append(name)
        return None

    raw = (
        b"DKIM-Signature: v=1; a=rsa-sha256; d=baccredomatic.cr; s=prueba; h=subject:date;"
        b" bh=AAAA; b=BBBB\r\n" + bac_purchase(SENT)
    )
    assert not aligned_dkim(raw, "baccredomatic.cr", dns)
    assert asked == []


def test_dos_remitentes_se_rechaza():
    raw = bac_purchase(SENT).replace(b"From: ", b"From: avisos@evil.example\nFrom: ", 1)
    assert verify_email(sign(raw, "baccredomatic.cr"), NOW, DNS) is Rejection.FORMAT


def test_correo_demasiado_grande():
    raw = bac_purchase(SENT) + b"x" * (MAX_BYTES + 1)
    assert verify_email(raw, NOW, DNS) is Rejection.SIZE


def test_basura_no_es_un_correo():
    assert verify_email(b"\x00\x01 no es un correo", NOW, DNS) in (
        Rejection.FORMAT,
        Rejection.SENDER,
    )
