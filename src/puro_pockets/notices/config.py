"""Configuración del servicio de avisos bancarios (Hito 12, etapa B) desde variables de entorno.

- `BANK_NOTICES_ENABLED` (por defecto `false`): apagado, el servicio arranca pero responde 503 a
  todo correo y no toca la base para escribir.
- `NOTICES_DATABASE_URL`: rol propio `pp_notices` (scripts/create_notices_role.sql). Obligatoria y
  **sin** respaldo a `DATABASE_URL`: el servicio nunca usa el rol propietario.
- Encendido, también son obligatorias `NOTICES_HMAC_SECRET` (≥32 bytes, compartida con el Email
  Worker) y Cloudflare Access (`CF_ACCESS_TEAM_DOMAIN`, `NOTICES_CF_ACCESS_AUD`): la puerta solo
  se abre con las dos llaves.

Los mensajes nunca incluyen valores.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from puro_pockets.config import ConfigError, _bool, _int, _rate_range, _required, _timezone

MIN_SECRET_BYTES = 32
_HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}$")


@dataclass(frozen=True)
class NoticesSettings:
    database_url: str
    enabled: bool = False
    hmac_secret: bytes | None = None
    access_team_domain: str | None = None
    access_audience: str | None = None
    host: str = "0.0.0.0"
    port: int = 8090
    db_connect_timeout: int = 2
    app_timezone: str = "America/Costa_Rica"
    usd_rate_min: int = 300
    usd_rate_max: int = 1000


def _secret(env: Mapping[str, str]) -> bytes:
    raw = _required(env, "NOTICES_HMAC_SECRET").encode("utf-8")
    if len(raw) < MIN_SECRET_BYTES:
        raise ConfigError(
            f"NOTICES_HMAC_SECRET debe tener al menos {MIN_SECRET_BYTES} bytes "
            '(genéralo con: python -c "import secrets; print(secrets.token_urlsafe(48))").'
        )
    return raw


def _access(env: Mapping[str, str]) -> tuple[str, str]:
    team = env.get("CF_ACCESS_TEAM_DOMAIN", "").strip().lower()
    aud = env.get("NOTICES_CF_ACCESS_AUD", "").strip()
    if not team or not aud:
        raise ConfigError(
            "Con BANK_NOTICES_ENABLED=true son obligatorias CF_ACCESS_TEAM_DOMAIN y "
            "NOTICES_CF_ACCESS_AUD: la entrada de avisos solo se abre detrás de Cloudflare Access."
        )
    if not team.endswith(".cloudflareaccess.com") or not _HOSTNAME.match(team):
        raise ConfigError(
            "CF_ACCESS_TEAM_DOMAIN debe ser el dominio del equipo, como "
            "<equipo>.cloudflareaccess.com (sin https://)."
        )
    return team, aud


def load_notices_settings(env: Mapping[str, str] | None = None) -> NoticesSettings:
    """Lee la configuración. Si `env` es None, usa las variables del proceso."""
    env = os.environ if env is None else env
    rate_min, rate_max = _rate_range(env)
    enabled = _bool(env, "BANK_NOTICES_ENABLED", False)
    secret = team = aud = None
    if enabled:
        secret = _secret(env)
        team, aud = _access(env)
    return NoticesSettings(
        database_url=_required(env, "NOTICES_DATABASE_URL"),
        enabled=enabled,
        hmac_secret=secret,
        access_team_domain=team,
        access_audience=aud,
        host=env.get("NOTICES_HOST", "").strip() or "0.0.0.0",
        port=_int(env, "NOTICES_PORT", 8090),
        db_connect_timeout=_int(env, "DB_CONNECT_TIMEOUT", 2),
        app_timezone=_timezone(env, "APP_TIMEZONE"),
        usd_rate_min=rate_min,
        usd_rate_max=rate_max,
    )
