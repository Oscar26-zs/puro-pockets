"""Comprobación del rol de la base al arrancar el servicio de avisos (Hito 12, etapa B).

El servicio solo agrega avisos y sus movimientos. Antes de servir se comprueba que el rol de
`NOTICES_DATABASE_URL`:

- no es superusuario, no crea roles ni bases, no salta la seguridad por filas ni crea objetos en
  `public`;
- no puede modificar ni borrar (UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER) ninguna tabla;
- solo puede insertar en `bank_notices`, `expenses`, `incomes` e `idempotency_keys`;
- no puede leer ninguna tabla `oauth_*`.

Si algo falla, el servicio no arranca. Los mensajes nombran el permiso y la tabla, nunca datos.
"""

from __future__ import annotations

from sqlalchemy import Engine, text

from puro_pockets.api.readonly import _TABLES

FORBIDDEN = ("UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
INSERTABLE = frozenset({"bank_notices", "expenses", "incomes", "idempotency_keys"})


class UnsafeNoticesRole(RuntimeError):
    """El rol del servicio de avisos tiene más permisos de los necesarios."""


def _has(conn, oid: int, privilege: str) -> bool:
    return bool(
        conn.execute(
            text("SELECT has_table_privilege(current_user, :oid, :priv)"),
            {"oid": oid, "priv": privilege},
        ).scalar()
    )


def role_problems(engine: Engine) -> list[str]:
    problems: list[str] = []
    with engine.connect() as conn:
        role = conn.execute(
            text(
                "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles "
                "WHERE rolname = current_user"
            )
        ).one()
        if role.rolsuper:
            problems.append("el rol es superusuario")
        if role.rolcreaterole or role.rolcreatedb:
            problems.append("el rol puede crear roles o bases")
        if role.rolbypassrls:
            problems.append("el rol salta la seguridad por filas")
        if conn.execute(
            text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')")
        ).scalar():
            problems.append("el rol puede crear objetos en el esquema public")
        tables = conn.execute(_TABLES).all()
        if not any(t.name == "bank_notices" for t in tables):
            problems.append("no existe la tabla bank_notices (¿falta la migración 0009?)")
        for table in tables:
            for privilege in FORBIDDEN:
                if _has(conn, table.oid, privilege):
                    problems.append(f"{privilege} en la tabla {table.name}")
            if table.name not in INSERTABLE and _has(conn, table.oid, "INSERT"):
                problems.append(f"INSERT en la tabla {table.name}")
            if table.name.startswith("oauth_") and _has(conn, table.oid, "SELECT"):
                problems.append(f"SELECT en la tabla {table.name}")
        for name in sorted(INSERTABLE):
            if any(t.name == name for t in tables):
                oid = next(t.oid for t in tables if t.name == name)
                if not _has(conn, oid, "INSERT"):
                    problems.append(f"falta INSERT en la tabla {name}")
    return problems


def ensure_notices_role(engine: Engine) -> None:
    problems = role_problems(engine)
    if problems:
        raise UnsafeNoticesRole(
            "El rol de NOTICES_DATABASE_URL no es el adecuado: "
            + "; ".join(problems)
            + ". Usa el rol de scripts/create_notices_role.sql (ver README)."
        )
