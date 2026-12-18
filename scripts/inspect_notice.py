"""Diagnóstico de un aviso bancario REAL sin exponer sus datos (Hito 12).

Uso (en tu PC, con el correo descargado de Gmail: ⋮ → "Descargar mensaje"):

    uv run python scripts/inspect_notice.py C:\\ruta\\al\\aviso.eml

Imprime el remitente, los dominios que firman (DKIM d=), las partes del correo, el resultado del
lector y el texto que ve el lector con **todos los dígitos cambiados por 9** (montos, tarjetas,
autorizaciones, fechas). No verifica la firma ni consulta la red. Revisa la salida antes de
compartirla: los nombres de comercio y tu nombre siguen visibles; tápalos si quieres.

Nunca copies el .eml dentro del repositorio (regla no negociable 5).
"""

from __future__ import annotations

import re
import sys
from email import message_from_bytes, policy
from pathlib import Path

from puro_pockets.domain.bank_notices.inbound import ALLOWED_SENDERS, SIGNING_DOMAINS, parse_notice
from puro_pockets.domain.bank_notices.text import read_email


def _mask(text: str) -> str:
    return re.sub(r"\d", "9", text)


def main(path: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # consola de Windows
    raw = Path(path).read_bytes()
    msg = message_from_bytes(raw, policy=policy.compat32)
    content = read_email(raw)
    print(f"Remitente: {content.sender}")
    bank = ALLOWED_SENDERS.get(content.sender)
    print(f"Banco reconocido: {bank.value if bank else 'NO (remitente no permitido)'}")
    domains = []
    for header in msg.get_all("DKIM-Signature") or []:
        found = re.search(r"\bd=([^;\s]+)", str(header))
        signed = re.search(r"\bh=([^;]+)", str(header))
        has_from = bool(signed and "from" in signed.group(1).lower())
        if found:
            domains.append(f"{found.group(1)} (firma From: {'sí' if has_from else 'no'})")
    print(f"Firmas DKIM: {', '.join(domains) or 'ninguna'}")
    if bank:
        print(f"Dominio exigido: {SIGNING_DOMAINS[bank]}")
    parts = [p.get_content_type() for p in message_from_bytes(raw, policy=policy.default).walk()]
    print(f"Partes: {', '.join(parts)}")
    if bank:
        parsed = parse_notice(bank, content.text)
        print(f"Lector: {'OK, ' + parsed.type.value if parsed else 'NO RECONOCIDO'}")
    print("\n--- Texto que ve el lector (dígitos → 9) ---")
    print(_mask(content.text))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Uso: uv run python scripts/inspect_notice.py <aviso.eml>")
    main(sys.argv[1])
