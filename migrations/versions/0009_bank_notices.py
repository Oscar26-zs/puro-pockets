"""Avisos bancarios (Hito 12): fuentes, reglas, regla de salario y avisos (RN-60 a RN-74).

Conserva los datos del Hito 9/10; solo agrega tablas.

- `bank_sources`: cuenta IBAN o tarjeta (últimos 4) → bolsa. Una fuente activa no puede estar en dos
  bolsas (índice único parcial, RN-65).
- `bank_merchant_rules`: texto contenido en el comercio → categoría y, opcional, bolsa.
- `bank_salary_rule`: una sola fila (id = 1): cuenta, rango de monto y días (RN-66).
- `bank_notices`: avisos auténticos. `message_hash` y `dedupe_key` únicos (RN-62). Sin correo
  completo, titular ni enlaces (RN-73). Disparador: sin DELETE, y solo se pasa de
  `requiere_atencion` o `posible_salario` a `registrado` o `descartado` sin cambiar los datos.

El downgrade borra datos: se niega si hay filas, salvo con ALLOW_DESTRUCTIVE_DOWNGRADE=true.

Revision ID: 0009_bank_notices
Revises: 0008_month_closures
Create Date: 2026-12-09
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_bank_notices"
down_revision: str | None = "0008_month_closures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALLOW_ENV = "ALLOW_DESTRUCTIVE_DOWNGRADE"
TABLES = ("bank_notices", "bank_salary_rule", "bank_merchant_rules", "bank_sources")

GUARD_FUNCTION = """
CREATE FUNCTION pp_bank_notices_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Un aviso bancario no se borra (RN-69).' USING ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.status NOT IN ('requiere_atencion', 'posible_salario') THEN
    RAISE EXCEPTION 'Un aviso ya resuelto no se modifica (RN-69).'
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.status NOT IN ('registrado', 'descartado') THEN
    RAISE EXCEPTION 'Un aviso solo se resuelve a registrado o descartado (RN-69).'
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF (NEW.bank, NEW.notice_type, NEW.message_hash, NEW.raw_sha256, NEW.dedupe_key,
      NEW.received_at, NEW.occurred_at, NEW.currency, NEW.original_amount, NEW.merchant,
      NEW.description, NEW.source_id)
     IS DISTINCT FROM
     (OLD.bank, OLD.notice_type, OLD.message_hash, OLD.raw_sha256, OLD.dedupe_key,
      OLD.received_at, OLD.occurred_at, OLD.currency, OLD.original_amount, OLD.merchant,
      OLD.description, OLD.source_id) THEN
    RAISE EXCEPTION 'Los datos de un aviso no se modifican (RN-73).'
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$;
"""
GUARD_TRIGGER = "trg_bank_notices_guard"


def upgrade() -> None:
    op.create_table(
        "bank_sources",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("bank", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("last4", sa.CHAR(4), nullable=False),
        sa.Column(
            "pocket_id",
            sa.BigInteger(),
            sa.ForeignKey("pockets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("bank IN ('BAC','BN')", name="ck_bank_sources_bank"),
        sa.CheckConstraint("kind IN ('iban','card')", name="ck_bank_sources_kind"),
        sa.CheckConstraint("last4 ~ '^[0-9]{4}$'", name="ck_bank_sources_last4"),
        sa.CheckConstraint("active = (deactivated_at IS NULL)", name="ck_bank_sources_active"),
    )
    op.create_index(
        "ux_bank_sources_active",
        "bank_sources",
        ["bank", "kind", "last4"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "bank_merchant_rules",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("pattern", sa.Text(), nullable=False),
        sa.Column("category_id", sa.BigInteger(), sa.ForeignKey("categories.id"), nullable=False),
        sa.Column("pocket_id", sa.BigInteger(), sa.ForeignKey("pockets.id"), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "char_length(pattern) BETWEEN 2 AND 40", name="ck_bank_merchant_rules_pattern"
        ),
        sa.CheckConstraint(
            "active = (deactivated_at IS NULL)", name="ck_bank_merchant_rules_active"
        ),
    )
    op.create_table(
        "bank_salary_rule",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("source_id", sa.BigInteger(), sa.ForeignKey("bank_sources.id"), nullable=False),
        sa.Column("min_amount", sa.BigInteger(), nullable=False),
        sa.Column("max_amount", sa.BigInteger(), nullable=False),
        sa.Column("day_from", sa.Integer(), nullable=False),
        sa.Column("day_to", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_bank_salary_rule_single"),
        sa.CheckConstraint("min_amount > 0", name="ck_bank_salary_rule_min"),
        sa.CheckConstraint("max_amount >= min_amount", name="ck_bank_salary_rule_max"),
        sa.CheckConstraint("day_from BETWEEN 1 AND 31", name="ck_bank_salary_rule_from"),
        sa.CheckConstraint("day_to BETWEEN 1 AND 31", name="ck_bank_salary_rule_to"),
    )
    op.create_table(
        "bank_notices",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("bank", sa.Text(), nullable=False),
        sa.Column("notice_type", sa.Text(), nullable=True),
        sa.Column("message_hash", sa.CHAR(64), nullable=False),
        sa.Column("raw_sha256", sa.CHAR(64), nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("currency", sa.Text(), nullable=True),
        sa.Column("original_amount", sa.BigInteger(), nullable=True),
        sa.Column("merchant", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("source_id", sa.BigInteger(), sa.ForeignKey("bank_sources.id"), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attention_reason", sa.Text(), nullable=True),
        sa.Column(
            "expense_id",
            sa.BigInteger(),
            sa.ForeignKey("expenses.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "income_id",
            sa.BigInteger(),
            sa.ForeignKey("incomes.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("message_hash", name="ux_bank_notices_message_hash"),
        sa.UniqueConstraint("dedupe_key", name="ux_bank_notices_dedupe_key"),
        sa.CheckConstraint("bank IN ('BAC','BN')", name="ck_bank_notices_bank"),
        sa.CheckConstraint(
            "notice_type IS NULL OR notice_type IN ('compra','sinpe_debito','sinpe_credito')",
            name="ck_bank_notices_type",
        ),
        sa.CheckConstraint(
            "currency IS NULL OR currency IN ('CRC','USD')", name="ck_bank_notices_currency"
        ),
        sa.CheckConstraint(
            "original_amount IS NULL OR original_amount > 0", name="ck_bank_notices_amount"
        ),
        sa.CheckConstraint(
            "merchant IS NULL OR char_length(merchant) <= 120", name="ck_bank_notices_merchant"
        ),
        sa.CheckConstraint(
            "description IS NULL OR char_length(description) <= 120",
            name="ck_bank_notices_description",
        ),
        sa.CheckConstraint(
            "status IN ('registrado','requiere_atencion','posible_salario','descartado')",
            name="ck_bank_notices_status",
        ),
        sa.CheckConstraint(
            "attention_reason IS NULL OR attention_reason IN ('formato_no_reconocido',"
            "'fuente_desconocida','bolsa_archivada','mes_cerrado','posible_duplicado',"
            "'datos_no_validos','demasiado_antiguo','sin_tipo_de_cambio')",
            name="ck_bank_notices_reason",
        ),
        sa.CheckConstraint(
            "NOT (expense_id IS NOT NULL AND income_id IS NOT NULL)",
            name="ck_bank_notices_one_move",
        ),
        sa.CheckConstraint(
            "(status = 'registrado') = (expense_id IS NOT NULL OR income_id IS NOT NULL)",
            name="ck_bank_notices_registered",
        ),
        sa.CheckConstraint(
            "status <> 'requiere_atencion' OR attention_reason IS NOT NULL",
            name="ck_bank_notices_attention",
        ),
    )
    op.create_index("ix_bank_notices_status", "bank_notices", ["status"])
    op.execute(GUARD_FUNCTION)
    op.execute(
        f"CREATE TRIGGER {GUARD_TRIGGER} BEFORE UPDATE OR DELETE ON bank_notices "
        "FOR EACH ROW EXECUTE FUNCTION pp_bank_notices_guard()"
    )


def _has_data(connection: sa.Connection) -> bool:
    return bool(
        connection.execute(
            sa.text("SELECT " + " OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in TABLES))
        ).scalar()
    )


def downgrade() -> None:
    if os.environ.get(ALLOW_ENV, "").strip().lower() != "true" and _has_data(op.get_bind()):
        raise RuntimeError(
            "Downgrade de 0009_bank_notices cancelado: hay fuentes, reglas o avisos, y se "
            f"perderían. Haz un respaldo (README) y, solo si estás seguro, repite con "
            f"{ALLOW_ENV}=true."
        )
    op.execute(f"DROP TRIGGER IF EXISTS {GUARD_TRIGGER} ON bank_notices")
    op.execute("DROP FUNCTION IF EXISTS pp_bank_notices_guard()")
    for table in TABLES:
        op.drop_table(table)
