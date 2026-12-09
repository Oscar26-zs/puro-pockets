"""Almacén de avisos bancarios en memoria (Hito 12), con la semántica del almacén SQL.

Misma regla que la base: el aviso y su movimiento van juntos o no va nada; el identificador de
mensaje y la llave de RN-62 son únicos; un aviso resuelto no cambia.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from puro_pockets.domain.bank_notices.decide import SalaryRule
from puro_pockets.domain.errors import NoticeNotResolvable
from puro_pockets.services.notice_records import (
    NewNotice,
    NoticeDuplicate,
    NoticeRow,
    RuleRow,
    SourceRow,
    SourceTaken,
)
from puro_pockets.services.records import ExpenseRow, OperationTaken
from tests.fakes import InMemoryLedgerStore

OPEN = ("requiere_atencion", "posible_salario")


class InMemoryNoticesStore(InMemoryLedgerStore):
    def __init__(self, pockets=None) -> None:
        super().__init__(pockets)
        self.sources: list[SourceRow] = []
        self.merchant_rules: list[RuleRow] = []
        self.salary_rule: SalaryRule | None = None
        self.notices: list[NoticeRow] = []
        self._hashes: dict[int, tuple[str, str | None]] = {}  # id -> (message_hash, dedupe_key)

    # --- Configuración ---

    def list_sources(self):
        return list(self.sources)

    def add_source(self, bank, kind, last4, pocket_id, operation, respond):
        if operation.operation_id in self.operations:
            raise OperationTaken()
        if any(s.active and (s.bank, s.kind, s.last4) == (bank, kind, last4) for s in self.sources):
            raise SourceTaken()
        self.writes += 1
        source_id = len(self.sources) + 1
        self.sources.append(SourceRow(source_id, bank, kind, last4, pocket_id, True))
        response = respond(source_id)
        self._save_operation(operation, response)
        return response

    def deactivate_source(self, source_id, at, operation, respond):
        if operation.operation_id in self.operations:
            raise OperationTaken()
        self.writes += 1
        self.sources = [replace(s, active=False) if s.id == source_id else s for s in self.sources]
        response = respond()
        self._save_operation(operation, response)
        return response

    def list_merchant_rules(self):
        return list(self.merchant_rules)

    def add_merchant_rule(self, pattern, category_id, pocket_id, operation, respond):
        if operation.operation_id in self.operations:
            raise OperationTaken()
        self.writes += 1
        rule_id = len(self.merchant_rules) + 1
        self.merchant_rules.append(RuleRow(rule_id, pattern, category_id, pocket_id, True))
        response = respond(rule_id)
        self._save_operation(operation, response)
        return response

    def deactivate_merchant_rule(self, rule_id, at, operation, respond):
        if operation.operation_id in self.operations:
            raise OperationTaken()
        self.writes += 1
        self.merchant_rules = [
            replace(r, active=False) if r.id == rule_id else r for r in self.merchant_rules
        ]
        response = respond()
        self._save_operation(operation, response)
        return response

    def get_salary_rule(self):
        return self.salary_rule

    def set_salary_rule(self, rule, operation, respond):
        if operation.operation_id in self.operations:
            raise OperationTaken()
        self.writes += 1
        self.salary_rule = rule
        response = respond()
        self._save_operation(operation, response)
        return response

    # --- Avisos ---

    def notice_exists(self, message_hash, dedupe_key):
        return any(
            h == message_hash or (dedupe_key is not None and k == dedupe_key)
            for h, k in self._hashes.values()
        )

    def manual_expense_exists(self, amount_crc: int, day: date, pocket_id: int) -> bool:
        from_notice = {n.expense_id for n in self.notices if n.expense_id}
        return any(
            not e.voided
            and e.id not in from_notice
            and e.amount == amount_crc
            and e.expense_date == day
            and e.pocket_id == pocket_id
            for e in self.expenses
        )

    def _insert_expense(self, expense) -> int:
        self._guard([expense.month])
        self.writes += 1
        expense_id = len(self.expenses) + 1
        money = expense.money
        self.expenses.append(
            ExpenseRow(
                expense_id,
                expense.expense_date,
                expense.month,
                expense.pocket_id,
                expense.category_id,
                expense.description,
                money.currency,
                money.original_amount,
                money.exchange_rate,
                money.amount_crc,
                False,
                None,
                expense.recurring_id,
            )
        )
        return expense_id

    def _insert_income(self, income) -> int:
        return self._add_income(
            income.kind,
            income.income_date,
            income.budget_month,
            income.money,
            [],
            income.pending,
            income.source,
        )

    def record_notice(self, notice: NewNotice, expense, income, operation):
        if operation.operation_id in self.operations:
            raise OperationTaken()
        if self.notice_exists(notice.message_hash, notice.dedupe_key):
            raise NoticeDuplicate()
        # Atómico como la base: se valida el mes antes de escribir nada
        months = [m.month for m in (expense,) if m] + [m.budget_month for m in (income,) if m]
        self._guard(months)
        expense_id = self._insert_expense(expense) if expense else None
        income_id = self._insert_income(income) if income else None
        notice_id = len(self.notices) + 1
        self.notices.append(
            NoticeRow(
                notice_id,
                notice.bank,
                notice.notice_type,
                notice.received_at,
                notice.occurred_at,
                notice.currency,
                notice.original_amount,
                notice.merchant,
                notice.description,
                notice.source_id,
                notice.status,
                notice.reason,
                expense_id,
                income_id,
                None,
            )
        )
        self._hashes[notice_id] = (notice.message_hash, notice.dedupe_key)
        self._save_operation(operation, {"notice_id": notice_id})
        return self.notices[-1]

    def get_notice(self, notice_id):
        return next((n for n in self.notices if n.id == notice_id), None)

    def list_notices(self, statuses, limit):
        rows = [n for n in self.notices if not statuses or n.status in statuses]
        return sorted(rows, key=lambda n: -n.id)[:limit]

    def resolve_notice(
        self, notice_id, status, at, expense, income, link_income_id, operation, respond
    ):
        if operation.operation_id in self.operations:
            raise OperationTaken()
        row = self.get_notice(notice_id)
        if row is None or row.status not in OPEN:
            raise NoticeNotResolvable(f"N-{notice_id}", "ya se resolvió o no existe.")
        months = [m.month for m in (expense,) if m] + [m.budget_month for m in (income,) if m]
        self._guard(months)
        expense_id = self._insert_expense(expense) if expense else None
        income_id = self._insert_income(income) if income else link_income_id
        self.notices[self.notices.index(row)] = replace(
            row, status=status, expense_id=expense_id, income_id=income_id, resolved_at=at
        )
        response = respond(expense_id if expense_id is not None else income_id)
        self._save_operation(operation, response)
        return response
