"""Punto de entrada: `python -m puro_pockets.notifier` envía las notificaciones al celular.

Antes de empezar comprueba que el rol de `NOTIFIER_DATABASE_URL` es el propio (`puro_notifier`) y no
tiene más permisos; si no, sale con error. Después, en un ciclo:

1. da la bienvenida a los celulares recién suscritos;
2. procesa los eventos pendientes de la bandeja (`notification_outbox`);
3. una vez por hora, anota el aviso de cierre de mes pendiente (uno por mes);
4. toca el archivo de latido que usa la comprobación de salud de Compose.

Sin puertos: solo sale hacia los servicios de push (Google, Apple). Termina limpio con SIGTERM.
"""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time
from pathlib import Path

import anyio
from sqlalchemy import Engine, create_engine

from puro_pockets.config import ConfigError
from puro_pockets.db.notices_store import SqlNoticesStore
from puro_pockets.db.push_store import SqlNotifierStore
from puro_pockets.domain.money import RateRange
from puro_pockets.notifier.config import NotifierSettings, load_notifier_settings
from puro_pockets.notifier.role import UnsafeNotifierRole, ensure_notifier_role
from puro_pockets.notifier.webpush import WebPushSender
from puro_pockets.notifier.worker import Notifier
from puro_pockets.services.budget import local_today
from puro_pockets.services.ledger import LedgerService

logger = logging.getLogger("puro_pockets.notifier")

CLOSURE_CHECK_SECONDS = 3600


def notifier_engine(settings: NotifierSettings) -> Engine:
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=1,
        connect_args={"connect_timeout": settings.db_connect_timeout},
    )


def build_notifier(settings: NotifierSettings, engine: Engine) -> Notifier:
    ledger = LedgerService(
        SqlNoticesStore(engine),
        today=local_today(settings.app_timezone),
        rate_range=RateRange(settings.usd_rate_min, settings.usd_rate_max),
    )

    def overspent(month: str, pocket: str) -> int | None:
        summary = anyio.run(ledger.get_summary, month)
        for line in summary.pockets:
            if line.pocket == pocket and line.negative:
                value = line.available if line.available is not None else line.balance
                return value if value is not None and value < 0 else None
        return None

    def pending_closures() -> list[str]:
        summary = anyio.run(ledger.get_summary, None)
        return [item.month for item in summary.pending_closure]

    return Notifier(
        SqlNotifierStore(engine),
        WebPushSender(settings.vapid, settings.subject, ttl_seconds=settings.ttl_seconds),
        overspent=overspent,
        pending_closures=pending_closures,
        show_amounts=settings.show_amounts,
        manual_movements=settings.manual_movements,
    )


def run_forever(notifier: Notifier, settings: NotifierSettings, stop: threading.Event) -> None:
    heartbeat = Path(settings.heartbeat_file)
    next_closure_check = 0.0
    while not stop.is_set():
        try:
            if time.monotonic() >= next_closure_check:
                notifier.check_closures()
                next_closure_check = time.monotonic() + CLOSURE_CHECK_SECONDS
            processed = notifier.run_once()
            heartbeat.touch()
        except Exception as exc:  # noqa: BLE001 - base caída o similar: se reintenta en el ciclo
            logger.warning("Ciclo del notifier con error (%s); se reintenta", type(exc).__name__)
            processed = 0
        if processed == 0:
            stop.wait(settings.poll_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        settings = load_notifier_settings()
    except ConfigError as exc:
        print(f"Error de configuración del notifier: {exc}", file=sys.stderr)
        sys.exit(1)
    engine = notifier_engine(settings)
    try:
        ensure_notifier_role(engine)
    except UnsafeNotifierRole as exc:
        print(f"El notifier no arranca: {exc}", file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # noqa: BLE001 - sin base no hay servicio; sin detalles de conexión
        print(
            f"El notifier no arranca: no se pudo conectar a la base ({type(exc).__name__}).",
            file=sys.stderr,
        )
        sys.exit(3)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    logger.info(
        "Notifier: rol comprobado; montos en el texto=%s; registros manuales=%s; cada %ss",
        settings.show_amounts,
        settings.manual_movements,
        settings.poll_seconds,
    )
    run_forever(build_notifier(settings, engine), settings, stop)
    logger.info("Notifier detenido")


if __name__ == "__main__":
    main()
