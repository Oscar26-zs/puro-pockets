"""Lectura de los avisos de BAC y BN (Hito 12; RN-60, RN-62, RN-64, RN-68). Correos sintéticos."""

from datetime import UTC, datetime

import pytest

from puro_pockets.domain.bank_notices.inbound import email_from_raw, parse_notice
from puro_pockets.domain.bank_notices.model import Bank, NoticeType
from puro_pockets.domain.bank_notices.text import CR_ZONE
from puro_pockets.domain.money import Currency
from tests.notice_samples import bac_purchase, bac_sinpe, bn_purchase

SENT = datetime(2026, 12, 8, 22, 0, tzinfo=UTC)


def _read(raw: bytes):
    email = email_from_raw(raw, SENT)
    assert email is not None
    return parse_notice(email.bank, email.text)


def test_bac_sinpe_acreditado():
    notice = _read(bac_sinpe("credito", SENT, concept="Traspaso certificación prueba"))
    assert notice is not None
    assert (notice.bank, notice.type, notice.currency) == (
        Bank.BAC,
        NoticeType.SINPE_CREDITO,
        Currency.CRC,
    )
    assert notice.amount == 57_000 and notice.last4 == "3265"
    assert notice.reference == "2026120810224012641947158"
    assert notice.description == "Traspaso certificación prueba"  # RN-68: texto sin interpretar
    assert notice.occurred_at == datetime(2026, 12, 8, 15, 58, 44, tzinfo=CR_ZONE)
    assert notice.dedupe_key() == "BAC|sinpe_credito|2026120810224012641947158"
    assert notice.source_kind.value == "iban" and notice.is_credit


def test_bac_sinpe_debitado_sin_concepto():
    notice = _read(bac_sinpe("debito", SENT, reference="ABC123", amount="1,250.00"))
    assert notice is not None and notice.type is NoticeType.SINPE_DEBITO
    assert notice.amount == 1_250 and notice.description is None
    assert notice.dedupe_key() == "BAC|sinpe_debito|ABC123"  # la referencia es texto


def test_bac_sinpe_en_dolares_es_en_centavos():
    notice = _read(bac_sinpe("debito", SENT, amount="10.50", word="Dólares"))
    assert notice is not None and notice.currency is Currency.USD and notice.amount == 1_050


def test_bac_sinpe_hora_a_m_y_mediodia():
    morning = _read(bac_sinpe("debito", SENT, when="08/12/2026 09:05:00 a.m."))
    noon = _read(bac_sinpe("debito", SENT, when="08/12/2026 12:30:00 p.m."))
    midnight = _read(bac_sinpe("debito", SENT, when="08/12/2026 12:30:00 a.m."))
    assert morning.occurred_at.hour == 9
    assert noon.occurred_at.hour == 12
    assert midnight.occurred_at.hour == 0


def test_bac_compra_con_tarjeta():
    notice = _read(bac_purchase(SENT))
    assert notice is not None and notice.type is NoticeType.COMPRA
    assert (notice.merchant, notice.last4, notice.authorization) == (
        "TIENDA EJEMPLO SA",
        "2620",
        "123456",
    )
    assert notice.amount == 1_200 and notice.currency is Currency.CRC
    assert notice.occurred_at == datetime(2026, 12, 3, 21, 49, tzinfo=CR_ZONE)  # 24 h
    assert notice.reference == "987654321"
    assert notice.dedupe_key() == "BAC|compra|2620|123456|2026-12-03|CRC1200|987654321"
    assert notice.source_kind.value == "card"


def test_bn_compra_con_coma_decimal_redondea_a_colones():
    notice = _read(bn_purchase(SENT))
    assert notice is not None and notice.bank is Bank.BN
    assert notice.amount == 1_173  # CRC 1172,60 → colones enteros (half-up)
    assert notice.merchant == "COMERCIO DE PRUEBA EJEMPLO.COM"
    assert (notice.last4, notice.authorization, notice.reference) == ("2441", "212281", None)
    assert notice.occurred_at == datetime(2026, 12, 3, 18, 47, tzinfo=CR_ZONE)  # p.m.
    assert notice.dedupe_key() == "BN|compra|2441|212281|2026-12-03|CRC1173"


def test_bn_con_referencia_y_usd():
    notice = _read(bn_purchase(SENT, reference="REF99", total="USD 10.50"))
    assert notice is not None and notice.currency is Currency.USD and notice.amount == 1_050
    assert notice.reference == "REF99" and notice.dedupe_key().endswith("|REF99")


@pytest.mark.parametrize(
    "raw",
    [
        bac_purchase(SENT, kind="Retiro"),  # tipos fuera de RN-60
        bac_purchase(SENT, amount="CRC 0.00"),  # monto no positivo
        bac_purchase(SENT, when="Dic 33, 2026, 21:49"),  # fecha que no existe
        bac_purchase(SENT, authorization="sin numero"),
        bn_purchase(SENT, total="CRC abc"),
        bn_purchase(SENT, card="TARJETA 2441"),
        bn_purchase(SENT, when="Mes 3 de 2026"),
        bac_sinpe("credito", SENT, when="31/02/2026 03:58:44 p.m."),
        bac_sinpe("credito", SENT, amount="0.00"),
    ],
)
def test_formato_no_reconocido_da_none(raw):
    assert _read(raw) is None


def test_sinpe_ambiguo_no_se_reconoce():
    # menciona acreditar y debitar a la vez: no hay una plantilla única
    raw = bac_sinpe("credito", SENT, concept="se realizó debitando su cuenta falsa")
    assert _read(raw) is None


def test_remitente_no_permitido_no_se_lee():
    from tests.notice_samples import BAC_PURCHASE_FROM as BAC_FROM

    raw = bac_purchase(SENT).replace(
        BAC_FROM.encode(), b"BAC <notificaciones@baccredomatic.cr.evil.test>"
    )
    assert email_from_raw(raw, SENT) is None
    other = bac_purchase(SENT).replace(BAC_FROM.encode(), b"BN <bncontacto@bncr.fi.cr.evil.test>")
    assert email_from_raw(other, SENT) is None


def test_el_html_nunca_se_sigue():
    email = email_from_raw(bac_purchase(SENT), SENT)
    assert "tracker.example" not in email.text and "http" not in email.text


def test_message_id_y_fecha_del_encabezado():
    email = email_from_raw(bac_purchase(SENT, message_id="abc"), SENT)
    assert email.message_id == "abc@example.test" and email.sent_at == SENT


# --- Formato real de compra BAC (visto el 2026-12-16; datos sintéticos) ---


def test_compra_bac_formato_real_tarjeta_en_dos_lineas():
    raw = bac_purchase(
        SENT,
        card="MASTER:|************2620",
        when="Dic 16, 2026, 21:52",
        amount="CRC 8,450.00",
        kind="COMPRA",
    )
    email = email_from_raw(raw, SENT)
    assert email is not None and email.bank.value == "BAC"
    notice = parse_notice(email.bank, email.text)
    assert notice is not None
    assert notice.last4 == "2620"
    assert notice.amount == 8450
    assert notice.merchant == "TIENDA EJEMPLO SA"
    assert notice.occurred_at.hour == 21 and notice.occurred_at.minute == 52


def test_compra_bac_tarjeta_sin_numero_en_la_linea_siguiente_no_se_lee():
    raw = bac_purchase(SENT, card="MASTER:|sin número")
    email = email_from_raw(raw, SENT)
    assert email is not None
    assert parse_notice(email.bank, email.text) is None


def test_ambos_remitentes_de_bac_son_permitidos():
    from tests.notice_samples import BAC_FROM, BAC_PURCHASE_FROM

    sinpe = bac_sinpe("credito", SENT)
    assert BAC_FROM.encode() in sinpe and email_from_raw(sinpe, SENT) is not None
    compra = bac_purchase(SENT)
    assert BAC_PURCHASE_FROM.encode() in compra and email_from_raw(compra, SENT) is not None
