"""Entrada HTTP de los avisos bancarios (Hito 12, etapa B; RN-60, RN-61, RN-69).

Un solo endpoint, `POST /inbound`, que solo usa el Email Worker de Cloudflare:

- Apagado (`BANK_NOTICES_ENABLED=false`) → 503 sin leer el cuerpo.
- Sin token válido de Cloudflare Access (service token del Worker) → 403.
- Sin firma HMAC válida y reciente → 401.
- Más de 1 MB → 413.
- Correo no auténtico (forma, remitente, DKIM) → 422 con el motivo; no se guarda, solo se cuenta.
- Auténtico → se registra con `BankNoticeService.ingest` y responde 200 con el estado y `N-n`.

`GET /healthz` comprueba la base. Las respuestas y los registros nunca llevan montos, comercios,
conceptos, direcciones ni IBAN.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from puro_pockets.api.access import ACCESS_HEADER
from puro_pockets.domain.bank_notices.inbound import VerifiedEmail
from puro_pockets.notices.verify import (
    MAX_BYTES,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    DnsFunc,
    Rejection,
    check_request,
    verify_email,
)
from puro_pockets.services.bank_notices import IngestResult

logger = logging.getLogger("puro_pockets.notices")

Ingest = Callable[[VerifiedEmail], Awaitable[IngestResult]]


class _Access:
    async def verify(self, token: str | None) -> bool: ...  # pragma: no cover - protocolo


def _now() -> datetime:
    return datetime.now(UTC)


def build_app(
    *,
    enabled: bool,
    ingest: Ingest | None,
    hmac_secret: bytes | None,
    access: _Access | None,
    health: Callable[[], object] | None = None,
    dnsfunc: DnsFunc | None = None,
    now: Callable[[], datetime] = _now,
) -> FastAPI:
    if enabled and (ingest is None or not hmac_secret or access is None):
        raise ValueError("Encendido, el servicio necesita ingest, secreto HMAC y Access")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    rejected: Counter[str] = Counter()
    app.state.rejected = rejected

    def _error(status: int, detail: str) -> JSONResponse:
        return JSONResponse({"detail": detail}, status_code=status)

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        if health is not None:
            try:
                health()
            except Exception:  # noqa: BLE001 - sin detalles de conexión en la respuesta
                return _error(503, "base no disponible")
        return JSONResponse({"status": "ok", "enabled": enabled})

    @app.post("/inbound")
    async def inbound(request: Request) -> JSONResponse:
        if not enabled:
            return _error(503, "avisos bancarios apagados")
        assert ingest is not None and hmac_secret and access is not None
        if not await access.verify(request.headers.get(ACCESS_HEADER)):
            logger.warning("Petición sin Cloudflare Access válido")
            return _error(403, "acceso denegado")
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_BYTES:
            return _reject(Rejection.SIZE, 413)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                return _reject(Rejection.SIZE, 413)
        raw = bytes(body)
        received_at = now()
        if not check_request(
            hmac_secret,
            request.headers.get(TIMESTAMP_HEADER),
            request.headers.get(SIGNATURE_HEADER),
            raw,
            received_at,
        ):
            return _reject(Rejection.HMAC, 401)
        # DKIM consulta el DNS (bloqueante): fuera del bucle de eventos
        result = await anyio.to_thread.run_sync(verify_email, raw, received_at, dnsfunc)
        if isinstance(result, Rejection):
            return _reject(result, 422)
        outcome = await ingest(result)
        return JSONResponse(
            {"status": outcome.outcome, "reference": outcome.reference, "reason": outcome.reason}
        )

    def _reject(reason: Rejection, status: int) -> JSONResponse:
        rejected[reason.value] += 1
        logger.warning("No auténtico: motivo=%s total=%s", reason.value, sum(rejected.values()))
        return _error(status, f"rechazado: {reason.value}")

    return app
