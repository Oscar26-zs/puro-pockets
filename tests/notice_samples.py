"""Correos SINTÉTICOS con el formato de BAC y BN (Hito 12). Nunca se suben correos reales
(regla no negociable 5): nombres, cuentas y montos son inventados.
"""

from __future__ import annotations

from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime

BAC_FROM = "BAC - SINPE <notificaciones@baccredomatic.cr>"
BAC_PURCHASE_FROM = "BAC Credomatic <notificacionbac@baccredomatic.cr>"
BN_FROM = "BN Contacto Digital <bncontacto@bncr.fi.cr>"


def _message(sender: str, subject: str, message_id: str, sent_at: datetime) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "propietario@example.com"
    msg["Subject"] = subject
    msg["Date"] = format_datetime(sent_at)
    msg["Message-ID"] = f"<{message_id}@example.test>"
    return msg


def _html(rows: str) -> str:
    return (
        "<html><head><title>Aviso</title></head><body><table>"
        f"{rows}</table><img src='http://tracker.example/p.png' width='1' height='1'></body></html>"
    )


def bac_sinpe(
    kind: str,
    sent_at: datetime,
    *,
    reference: str = "2026120810224012641947158",
    iban_last4: str = "3265",
    amount: str = "57,000.00",
    concept: str = "Pago de prueba",
    when: str = "08/12/2026 03:58:44 p.m.",
    message_id: str = "sinpe-1",
    word: str = "Colones",
) -> bytes:
    """`kind` = 'credito' o 'debito'."""
    verb = (
        f"se acreditó en la cuenta IBAN CR4401XXXXXXXXXXXX{iban_last4}"
        if kind == "credito"
        else f"se realizó debitando su cuenta IBAN CR4401XXXXXXXXXXXX{iban_last4}"
    )
    tail = (
        f", por concepto de {concept}.Día y hora {when} "
        if kind == "credito"
        else f". Día y hora {when} "
    )
    body = (
        "<p>Hola TITULAR DE PRUEBA:</p><p>BAC le comunica que la transferencia SINPE en tiempo "
        f"real con el n&uacute;mero de referencia {reference}, {verb} por un monto de "
        f"{amount} {word}{tail}</p><p>Muchas gracias.</p>"
    )
    msg = _message(BAC_FROM, "Notificación de Transferencia SINPE", message_id, sent_at)
    msg.set_content(_html(f"<tr><td>{body}</td></tr>"), subtype="html")
    return msg.as_bytes()


def bac_purchase(
    sent_at: datetime,
    *,
    merchant: str = "TIENDA EJEMPLO SA",
    when: str = "Dic 3, 2026, 21:49",
    card: str = "MASTER ****2620",
    authorization: str = "123456",
    reference: str = "987654321",
    kind: str = "COMPRA",
    amount: str = "CRC 1,200.00",
    message_id: str = "bac-compra-1",
    sender: str = BAC_PURCHASE_FROM,
) -> bytes:
    """Formato real visto el 2026-12-16: cada etiqueta en su celda y el valor en la siguiente; la
    tarjeta como "MASTER:" y "************2620" (usa `card="MASTER:|************2620"`)."""
    card_label, _, card_value = card.partition("|")
    rows = [
        ("Comercio:", merchant),
        ("Ciudad y país:", "CIUDAD, Costa Rica"),
        ("Fecha:", when),
        (card_label, card_value) if card_value else (card, ""),
        ("Autorización:", authorization),
        ("Referencia:", reference),
        ("Tipo de Transacción:", kind),
        ("Monto:", amount),
    ]
    body = "".join(f"<tr><td>{label}</td></tr><tr><td>{value}</td></tr>" for label, value in rows)
    msg = _message(sender, "Notificación de transacción", message_id, sent_at)
    msg.set_content(
        _html(
            "<tr><td>Hola TITULAR DE PRUEBA</td></tr>"
            "<tr><td>A continuación le detallamos la transacción realizada:</td></tr>" + body
        ),
        subtype="html",
    )
    return msg.as_bytes()


def bn_purchase(
    sent_at: datetime,
    *,
    merchant: str = "COMERCIO DE PRUEBA  EJEMPLO.COM",
    when: str = "Dic 3, 2026 - 6:47 p.m.",
    card: str = "VISA************2441",
    authorization: str = "212281",
    reference: str = "",
    total: str = "CRC 1172,60",
    message_id: str = "bn-compra-1",
) -> bytes:
    text = (
        "Estimado señor(a): TITULAR DE PRUEBA\nReciba un cordial saludo de parte del Banco "
        "Nacional.\n\nPor este medio le hacemos llegar el comprobante de Comprarealizada.\n\n"
        f"{merchant}\n{when}\n{card}\nNRO. AUT:\n{authorization}\nREF:\n{reference}\n\n"
        f"TOTAL:\n{total}\nEstimado cliente, esta notificación es generada de forma automática.\n"
    )
    msg = _message(BN_FROM, "Voucher Digital", message_id, sent_at)
    msg.set_content(text)
    msg.add_alternative("<html><body><p>Voucher</p></body></html>", subtype="html")
    return msg.as_bytes()
