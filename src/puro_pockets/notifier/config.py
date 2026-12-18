"""Configuración del servicio `notifier` (notificaciones al celular) desde variables de entorno.

- `NOTIFIER_DATABASE_URL`: rol propio `puro_notifier` (scripts/create_notifier_role.sql).
  Obligatoria y **sin** respaldo a `DATABASE_URL`: el servicio nunca usa el rol propietario.
- `PUSH_VAPID_PRIVATE_KEY` y `PUSH_VAPID_PUBLIC_KEY`: la pareja de claves del servidor
  (scripts/generate_vapid_keys.py). La pública va también al dashboard.
- `PUSH_VAPID_SUBJECT`: contacto que ven Google y Apple (`https://…` o `mailto:…`). Por defecto,
  `https://<DASHBOARD_PUBLIC_HOSTNAME>`; nunca se usa el correo del propietario sin que lo pida.
- `NOTIFY_SHOW_AMOUNTS` (por defecto `false`): montos y comercios en el texto, que se lee en la
  pantalla bloqueada. `NOTIFY_MANUAL_MOVEMENTS` (por defecto `false`): anunciar también lo que se
  registra con Claude.

Los mensajes de error nunca incluyen valores.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from puro_pockets.config import ConfigError, _bool, _int, _rate_range, _required, _timezone
from puro_pockets.notifier.webpush import InvalidVapidKeys, VapidKeys


@dataclass(frozen=True)
class NotifierSettings:
    database_url: str
    vapid: VapidKeys
    subject: str
    show_amounts: bool = False
    manual_movements: bool = False
    poll_seconds: int = 5
    ttl_seconds: int = 86_400
    heartbeat_file: str = "/tmp/notifier-heartbeat"
    db_connect_timeout: int = 2
    app_timezone: str = "America/Costa_Rica"
    usd_rate_min: int = 300
    usd_rate_max: int = 1000


def _subject(env: Mapping[str, str]) -> str:
    subject = env.get("PUSH_VAPID_SUBJECT", "").strip()
    if not subject:
        host = env.get("DASHBOARD_PUBLIC_HOSTNAME", "").strip().lower()
        if not host:
            raise ConfigError(
                "Falta PUSH_VAPID_SUBJECT (https://<tu dominio> o mailto:…) o "
                "DASHBOARD_PUBLIC_HOSTNAME para derivarlo."
            )
        subject = f"https://{host}"
    if not (subject.startswith("https://") or subject.startswith("mailto:")):
        raise ConfigError("PUSH_VAPID_SUBJECT debe empezar con https:// o mailto:.")
    return subject


def _ranged(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    value = _int(env, name, default)
    if not low <= value <= high:
        raise ConfigError(f"{name} debe estar entre {low} y {high}.")
    return value


def load_notifier_settings(env: Mapping[str, str] | None = None) -> NotifierSettings:
    """Lee la configuración. Si `env` es None, usa las variables del proceso."""
    env = os.environ if env is None else env
    try:
        vapid = VapidKeys.from_strings(
            _required(env, "PUSH_VAPID_PRIVATE_KEY"), _required(env, "PUSH_VAPID_PUBLIC_KEY")
        )
    except InvalidVapidKeys as exc:
        raise ConfigError(f"{exc} Genera la pareja con scripts/generate_vapid_keys.py.") from exc
    rate_min, rate_max = _rate_range(env)
    return NotifierSettings(
        database_url=_required(env, "NOTIFIER_DATABASE_URL"),
        vapid=vapid,
        subject=_subject(env),
        show_amounts=_bool(env, "NOTIFY_SHOW_AMOUNTS", False),
        manual_movements=_bool(env, "NOTIFY_MANUAL_MOVEMENTS", False),
        poll_seconds=_ranged(env, "NOTIFIER_POLL_SECONDS", 5, 1, 300),
        ttl_seconds=_ranged(env, "PUSH_TTL_SECONDS", 86_400, 60, 2_419_200),
        heartbeat_file=env.get("NOTIFIER_HEARTBEAT_FILE", "").strip() or "/tmp/notifier-heartbeat",
        db_connect_timeout=_int(env, "DB_CONNECT_TIMEOUT", 2),
        app_timezone=_timezone(env, "APP_TIMEZONE"),
        usd_rate_min=rate_min,
        usd_rate_max=rate_max,
    )
