"""Comprobación del rol de la base al arrancar el servicio `notifier`.

El servicio lee los datos de negocio (para armar los mensajes y saber si una bolsa quedó en
negativo) y solo escribe en sus dos tablas. Antes de empezar se comprueba que el rol de
`NOTIFIER_DATABASE_URL`:

- no es superusuario, no crea roles ni bases, no salta la seguridad por filas ni crea objetos;
- no escribe en ninguna tabla, salvo INSERT/UPDATE en `notification_outbox` y UPDATE/DELETE en
  `push_subscriptions`, y tiene esos permisos y el SELECT de ambas;
- no lee ninguna tabla `oauth_*`.

Si algo falla, el servicio no arranca. Los mensajes nombran el permiso y la tabla, nunca datos.
"""

from __future__ import annotations

from sqlalchemy import Engine

from puro_pockets.api.readonly import role_problems as _role_problems

NOTIFIER_WRITES = {
    "notification_outbox": frozenset({"INSERT", "UPDATE"}),
    "push_subscriptions": frozenset({"UPDATE", "DELETE"}),
}
NOTIFIER_REQUIRED = {
    "notification_outbox": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "push_subscriptions": frozenset({"SELECT", "UPDATE", "DELETE"}),
    "expenses": frozenset({"SELECT"}),
    "bank_notices": frozenset({"SELECT"}),
}


class UnsafeNotifierRole(RuntimeError):
    """El rol del notifier tiene más (o menos) permisos de los necesarios."""


def role_problems(engine: Engine) -> list[str]:
    return _role_problems(engine, allowed_writes=NOTIFIER_WRITES, required=NOTIFIER_REQUIRED)


def ensure_notifier_role(engine: Engine) -> None:
    problems = role_problems(engine)
    if problems:
        raise UnsafeNotifierRole(
            "El rol de NOTIFIER_DATABASE_URL no es el adecuado: "
            + "; ".join(problems)
            + ". Usa el rol de scripts/create_notifier_role.sql (ver README)."
        )
