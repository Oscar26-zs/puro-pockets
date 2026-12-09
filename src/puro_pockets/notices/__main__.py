"""Punto de entrada: `python -m puro_pockets.notices` arranca la entrada de avisos bancarios.

Antes de servir comprueba que el rol de `NOTICES_DATABASE_URL` es el propio (`pp_notices`) y no
tiene más permisos; si no, sale con error. Apagado (`BANK_NOTICES_ENABLED=false`) arranca igual y
responde 503 a todo correo.
"""

from __future__ import annotations

import logging
import sys
from functools import partial

import uvicorn
from sqlalchemy import Engine, create_engine

from puro_pockets.api.access import AccessVerifier
from puro_pockets.config import ConfigError
from puro_pockets.db.engine import check_database
from puro_pockets.db.notices_store import SqlNoticesStore
from puro_pockets.domain.money import RateRange
from puro_pockets.notices.app import build_app
from puro_pockets.notices.config import NoticesSettings, load_notices_settings
from puro_pockets.notices.role import UnsafeNoticesRole, ensure_notices_role
from puro_pockets.services.bank_notices import BankNoticeService
from puro_pockets.services.budget import local_today

logger = logging.getLogger("puro_pockets.notices")


def notices_engine(settings: NoticesSettings) -> Engine:
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=2,
        connect_args={"connect_timeout": settings.db_connect_timeout},
    )


def build_from_settings(settings: NoticesSettings, engine: Engine):
    service = BankNoticeService(
        SqlNoticesStore(engine),
        today=local_today(settings.app_timezone),
        rate_range=RateRange(settings.usd_rate_min, settings.usd_rate_max),
    )
    access = None
    if settings.enabled and settings.access_team_domain and settings.access_audience:
        access = AccessVerifier(settings.access_team_domain, settings.access_audience)
    return build_app(
        enabled=settings.enabled,
        ingest=service.ingest if settings.enabled else None,
        hmac_secret=settings.hmac_secret,
        access=access,
        health=partial(check_database, engine),
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        settings = load_notices_settings()
    except ConfigError as exc:
        print(f"Error de configuración de avisos: {exc}", file=sys.stderr)
        sys.exit(1)
    engine = notices_engine(settings)
    try:
        ensure_notices_role(engine)
    except UnsafeNoticesRole as exc:
        print(f"Los avisos no arrancan: {exc}", file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # noqa: BLE001 - sin base no hay servicio; sin detalles de conexión
        print(
            f"Los avisos no arrancan: no se pudo conectar a la base ({type(exc).__name__}).",
            file=sys.stderr,
        )
        sys.exit(3)
    if settings.enabled:
        logger.info(
            "Avisos bancarios ENCENDIDOS: Cloudflare Access (equipo %s) y firma HMAC obligatorios",
            settings.access_team_domain,
        )
    else:
        logger.info("Avisos bancarios apagados (BANK_NOTICES_ENABLED=false): todo correo → 503")
    uvicorn.run(
        build_from_settings(settings, engine),
        host=settings.host,
        port=settings.port,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
