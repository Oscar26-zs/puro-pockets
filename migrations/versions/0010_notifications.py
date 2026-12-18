"""Notificaciones al celular (Web Push): suscripciones y bandeja de salida.

Conserva los datos del Hito 12; solo agrega tablas, una función y disparadores.

- `push_subscriptions`: la "dirección" de cada celular que activó las notificaciones (URL del
  servicio de push y sus dos claves públicas). La clave primaria es el SHA-256 de la URL, sin
  secuencia, para que el dashboard pueda insertar sin permiso sobre secuencias.
- `notification_outbox`: un evento por registro nuevo, escrito en la MISMA transacción que el
  registro (gasto, ingreso, transferencia o aviso bancario) por el disparador
  `pp_notification_outbox()`. No guarda montos ni textos: el servicio `notifier` arma el mensaje
  al enviarlo leyendo el registro. Si el registro se revierte, el evento también.
- La función es SECURITY DEFINER (dueño: el rol propietario de la migración), así los roles
  limitados que registran (`pp_notices`) no necesitan permiso sobre la bandeja.

El downgrade se niega si hay suscripciones (los celulares tendrían que volver a activarse), salvo
con ALLOW_DESTRUCTIVE_DOWNGRADE=true. La bandeja de salida no se protege: es un historial operativo
sin montos ni textos, y protegerla bloquearía el downgrade de cualquier base con movimientos.

Revision ID: 0010_notifications
Revises: 0009_bank_notices
Create Date: 2026-12-18
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_notifications"
down_revision: str | None = "0009_bank_notices"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALLOW_ENV = "ALLOW_DESTRUCTIVE_DOWNGRADE"
TABLES = ("notification_outbox", "push_subscriptions")

# Tabla de origen → tipo de evento
SOURCES = {
    "expenses": "expense",
    "incomes": "income",
    "transfers": "transfer",
    "bank_notices": "notice",
}

OUTBOX_FUNCTION = """
CREATE FUNCTION pp_notification_outbox() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  INSERT INTO public.notification_outbox (kind, ref_id) VALUES (TG_ARGV[0], NEW.id);
  RETURN NULL;
END $$;
"""


def _trigger(table: str) -> str:
    return f"trg_{table}_notify"


def upgrade() -> None:
    op.create_table(
        "push_subscriptions",
        sa.Column("endpoint_sha256", sa.CHAR(64), primary_key=True),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.Text(), nullable=False),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column("welcomed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "endpoint LIKE 'https://%' AND char_length(endpoint) <= 2048",
            name="ck_push_subscriptions_endpoint",
        ),
        sa.CheckConstraint(
            "p256dh ~ '^[A-Za-z0-9_-]{80,100}$'", name="ck_push_subscriptions_p256dh"
        ),
        sa.CheckConstraint("auth ~ '^[A-Za-z0-9_-]{16,32}$'", name="ck_push_subscriptions_auth"),
        sa.CheckConstraint("failures >= 0", name="ck_push_subscriptions_failures"),
    )
    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("ref_id", sa.BigInteger(), nullable=True),
        sa.Column("dedupe_key", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="pendiente"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("dedupe_key", name="ux_notification_outbox_dedupe_key"),
        sa.CheckConstraint(
            "kind IN ('expense','income','transfer','notice','closure_pending')",
            name="ck_notification_outbox_kind",
        ),
        sa.CheckConstraint(
            "status IN ('pendiente','enviado','omitido','fallido')",
            name="ck_notification_outbox_status",
        ),
        sa.CheckConstraint(
            "(kind = 'closure_pending') = (ref_id IS NULL)", name="ck_notification_outbox_ref"
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_notification_outbox_attempts"),
    )
    op.create_index(
        "ix_notification_outbox_pending",
        "notification_outbox",
        ["id"],
        postgresql_where=sa.text("status = 'pendiente'"),
    )
    op.execute(OUTBOX_FUNCTION)
    # Nadie más que los disparadores debe llamarla
    op.execute("REVOKE ALL ON FUNCTION pp_notification_outbox() FROM PUBLIC")
    for table, kind in SOURCES.items():
        op.execute(
            f"CREATE TRIGGER {_trigger(table)} AFTER INSERT ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION pp_notification_outbox('{kind}')"
        )


def _has_subscriptions(connection: sa.Connection) -> bool:
    return bool(
        connection.execute(sa.text("SELECT EXISTS (SELECT 1 FROM push_subscriptions)")).scalar()
    )


def downgrade() -> None:
    if os.environ.get(ALLOW_ENV, "").strip().lower() != "true" and _has_subscriptions(
        op.get_bind()
    ):
        raise RuntimeError(
            "Downgrade de 0010_notifications cancelado: hay celulares suscritos a las "
            "notificaciones, y se perderían. Haz un respaldo (README) y, solo si estás seguro, "
            f"repite con {ALLOW_ENV}=true."
        )
    for table in SOURCES:
        op.execute(f"DROP TRIGGER IF EXISTS {_trigger(table)} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS pp_notification_outbox()")
    for table in TABLES:
        op.drop_table(table)
