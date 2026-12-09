"""Almacén SQL de avisos bancarios (Hito 12, migración 0009).

El aviso y su movimiento se guardan en UNA transacción, con la guardia de mes cerrado primero (mismo
orden de bloqueos que el resto: guardia, filas). Los índices únicos de `message_hash` y `dedupe_key`
resuelven en la base los avisos iguales simultáneos: el que pierde revierte todo, con su
movimiento
(RN-62). No se guarda el correo, el titular ni enlaces (RN-73).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    Column,
    Connection,
    DateTime,
    Integer,
    SmallInteger,
    Table,
    Text,
    and_,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError

from puro_pockets.db.budget_store import constraint_name, expenses, metadata
from puro_pockets.db.ledger_store import SqlLedgerStore
from puro_pockets.domain.bank_notices.decide import SalaryRule
from puro_pockets.services.notice_records import (
    NewNotice,
    NoticeDuplicate,
    NoticeRow,
    RuleRow,
    SourceRow,
    SourceTaken,
)
from puro_pockets.services.records import NewExpense, NewIncome, Operation

bank_sources = Table(
    "bank_sources",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("bank", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("last4", CHAR(4), nullable=False),
    Column("pocket_id", BigInteger, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("deactivated_at", DateTime(timezone=True)),
)
bank_merchant_rules = Table(
    "bank_merchant_rules",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("pattern", Text, nullable=False),
    Column("category_id", BigInteger, nullable=False),
    Column("pocket_id", BigInteger),
    Column("active", Boolean, nullable=False),
    Column("deactivated_at", DateTime(timezone=True)),
)
bank_salary_rule = Table(
    "bank_salary_rule",
    metadata,
    Column("id", SmallInteger, primary_key=True),
    Column("source_id", BigInteger, nullable=False),
    Column("min_amount", BigInteger, nullable=False),
    Column("max_amount", BigInteger, nullable=False),
    Column("day_from", Integer, nullable=False),
    Column("day_to", Integer, nullable=False),
)
bank_notices = Table(
    "bank_notices",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("bank", Text, nullable=False),
    Column("notice_type", Text),
    Column("message_hash", CHAR(64), nullable=False),
    Column("raw_sha256", CHAR(64), nullable=False),
    Column("dedupe_key", Text),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("occurred_at", DateTime(timezone=True)),
    Column("currency", Text),
    Column("original_amount", BigInteger),
    Column("merchant", Text),
    Column("description", Text),
    Column("source_id", BigInteger),
    Column("status", Text, nullable=False),
    Column("attention_reason", Text),
    Column("expense_id", BigInteger),
    Column("income_id", BigInteger),
    Column("resolved_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
)

MESSAGE_INDEX = "ux_bank_notices_message_hash"
DEDUPE_INDEX = "ux_bank_notices_dedupe_key"
SOURCE_INDEX = "ux_bank_sources_active"
OPEN_STATUSES = ("requiere_atencion", "posible_salario")

NOTICE_COLUMNS = (
    bank_notices.c.id,
    bank_notices.c.bank,
    bank_notices.c.notice_type,
    bank_notices.c.received_at,
    bank_notices.c.occurred_at,
    bank_notices.c.currency,
    bank_notices.c.original_amount,
    bank_notices.c.merchant,
    bank_notices.c.description,
    bank_notices.c.source_id,
    bank_notices.c.status,
    bank_notices.c.attention_reason,
    bank_notices.c.expense_id,
    bank_notices.c.income_id,
    bank_notices.c.resolved_at,
)


def _notice_row(r) -> NoticeRow:
    return NoticeRow(
        r.id,
        r.bank,
        r.notice_type,
        r.received_at,
        r.occurred_at,
        r.currency,
        r.original_amount,
        r.merchant,
        r.description,
        r.source_id,
        r.status,
        r.attention_reason,
        r.expense_id,
        r.income_id,
        r.resolved_at,
    )


class SqlNoticesStore(SqlLedgerStore):
    # --- Fuentes (RN-65) ---

    def list_sources(self) -> list[SourceRow]:
        with self._engine.connect() as conn:
            rows = conn.execute(select(bank_sources).order_by(bank_sources.c.id)).all()
        return [SourceRow(r.id, r.bank, r.kind, r.last4, r.pocket_id, r.active) for r in rows]

    def add_source(self, bank, kind, last4, pocket_id, operation: Operation, respond) -> dict:
        def work(conn: Connection) -> dict:
            source_id = conn.execute(
                insert(bank_sources)
                .values(bank=bank, kind=kind, last4=last4, pocket_id=pocket_id, active=True)
                .returning(bank_sources.c.id)
            ).scalar_one()
            return respond(source_id)

        try:
            return self._write(operation, work)
        except IntegrityError as exc:
            if constraint_name(exc) == SOURCE_INDEX:
                raise SourceTaken() from None
            raise

    def deactivate_source(self, source_id, at, operation: Operation, respond) -> dict:
        def work(conn: Connection) -> dict:
            conn.execute(
                update(bank_sources)
                .where((bank_sources.c.id == source_id) & bank_sources.c.active.is_(True))
                .values(active=False, deactivated_at=at)
            )
            return respond()

        return self._write(operation, work)

    # --- Reglas por comercio y de salario ---

    def list_merchant_rules(self) -> list[RuleRow]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(bank_merchant_rules).order_by(bank_merchant_rules.c.id)
            ).all()
        return [RuleRow(r.id, r.pattern, r.category_id, r.pocket_id, r.active) for r in rows]

    def add_merchant_rule(self, pattern, category_id, pocket_id, operation: Operation, respond):
        def work(conn: Connection) -> dict:
            rule_id = conn.execute(
                insert(bank_merchant_rules)
                .values(pattern=pattern, category_id=category_id, pocket_id=pocket_id, active=True)
                .returning(bank_merchant_rules.c.id)
            ).scalar_one()
            return respond(rule_id)

        return self._write(operation, work)

    def deactivate_merchant_rule(self, rule_id, at, operation: Operation, respond) -> dict:
        def work(conn: Connection) -> dict:
            conn.execute(
                update(bank_merchant_rules)
                .where((bank_merchant_rules.c.id == rule_id) & bank_merchant_rules.c.active)
                .values(active=False, deactivated_at=at)
            )
            return respond()

        return self._write(operation, work)

    def get_salary_rule(self) -> SalaryRule | None:
        with self._engine.connect() as conn:
            r = conn.execute(select(bank_salary_rule).where(bank_salary_rule.c.id == 1)).first()
        if r is None:
            return None
        return SalaryRule(r.source_id, r.min_amount, r.max_amount, r.day_from, r.day_to)

    def set_salary_rule(self, rule, operation: Operation, respond) -> dict:
        def work(conn: Connection) -> dict:
            conn.execute(delete(bank_salary_rule).where(bank_salary_rule.c.id == 1))
            if rule is not None:
                conn.execute(
                    insert(bank_salary_rule).values(
                        id=1,
                        source_id=rule.source_id,
                        min_amount=rule.min_amount,
                        max_amount=rule.max_amount,
                        day_from=rule.day_from,
                        day_to=rule.day_to,
                    )
                )
            return respond()

        return self._write(operation, work)

    # --- Avisos ---

    def notice_exists(self, message_hash: str, dedupe_key: str | None) -> bool:
        condition = bank_notices.c.message_hash == message_hash
        if dedupe_key is not None:
            condition = condition | (bank_notices.c.dedupe_key == dedupe_key)
        with self._engine.connect() as conn:
            return conn.execute(select(bank_notices.c.id).where(condition)).first() is not None

    def manual_expense_exists(self, amount_crc: int, day: date, pocket_id: int) -> bool:
        from_notice = select(bank_notices.c.expense_id).where(
            bank_notices.c.expense_id.is_not(None)
        )
        query = select(expenses.c.id).where(
            and_(
                expenses.c.voided.is_(False),
                expenses.c.amount == amount_crc,
                expenses.c.expense_date == day,
                expenses.c.pocket_id == pocket_id,
                expenses.c.id.not_in(from_notice),
            )
        )
        with self._engine.connect() as conn:
            return conn.execute(query.limit(1)).first() is not None

    def record_notice(
        self,
        notice: NewNotice,
        expense: NewExpense | None,
        income: NewIncome | None,
        operation: Operation,
    ) -> NoticeRow:
        def work(conn: Connection) -> dict:
            months = [m.month for m in (expense,) if m] + [m.budget_month for m in (income,) if m]
            if months:
                self._guard_months(conn, months)
            expense_id = self._insert_expense(conn, expense) if expense else None
            income_id = self._insert_income(conn, income) if income else None
            notice_id = conn.execute(
                insert(bank_notices)
                .values(
                    bank=notice.bank,
                    notice_type=notice.notice_type,
                    message_hash=notice.message_hash,
                    raw_sha256=notice.raw_sha256,
                    dedupe_key=notice.dedupe_key,
                    received_at=notice.received_at,
                    occurred_at=notice.occurred_at,
                    currency=notice.currency,
                    original_amount=notice.original_amount,
                    merchant=notice.merchant,
                    description=notice.description,
                    source_id=notice.source_id,
                    status=notice.status,
                    attention_reason=notice.reason,
                    expense_id=expense_id,
                    income_id=income_id,
                )
                .returning(bank_notices.c.id)
            ).scalar_one()
            return {"notice_id": notice_id}

        try:
            response = self._write(operation, work)
        except IntegrityError as exc:
            if constraint_name(exc) in (MESSAGE_INDEX, DEDUPE_INDEX):
                raise NoticeDuplicate() from None
            raise
        row = self.get_notice(response["notice_id"])
        assert row is not None
        return row

    def get_notice(self, notice_id: int) -> NoticeRow | None:
        with self._engine.connect() as conn:
            r = conn.execute(select(*NOTICE_COLUMNS).where(bank_notices.c.id == notice_id)).first()
        return None if r is None else _notice_row(r)

    def list_notices(self, statuses: Sequence[str] | None, limit: int) -> list[NoticeRow]:
        query = select(*NOTICE_COLUMNS).order_by(bank_notices.c.id.desc()).limit(limit)
        if statuses:
            query = query.where(bank_notices.c.status.in_(list(statuses)))
        with self._engine.connect() as conn:
            return [_notice_row(r) for r in conn.execute(query)]

    def resolve_notice(
        self,
        notice_id,
        status,
        at: datetime,
        expense,
        income,
        link_income_id,
        operation: Operation,
        respond: Callable[[int | None], dict],
    ) -> dict:
        from puro_pockets.domain.errors import NoticeNotResolvable

        def work(conn: Connection) -> dict:
            months = [m.month for m in (expense,) if m] + [m.budget_month for m in (income,) if m]
            if months:
                self._guard_months(conn, months)
            expense_id = self._insert_expense(conn, expense) if expense else None
            income_id = self._insert_income(conn, income) if income else link_income_id
            changed = conn.execute(
                update(bank_notices)
                .where((bank_notices.c.id == notice_id) & bank_notices.c.status.in_(OPEN_STATUSES))
                .values(
                    status=status,
                    expense_id=expense_id,
                    income_id=income_id,
                    resolved_at=at,
                )
            ).rowcount
            if changed == 0:
                raise NoticeNotResolvable(f"N-{notice_id}", "ya se resolvió o no existe.")
            return respond(expense_id if expense_id is not None else income_id)

        return self._write(operation, work)
