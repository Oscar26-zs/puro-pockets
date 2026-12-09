"""Registros que intercambian el servicio de avisos bancarios y su almacén (Hito 12)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from puro_pockets.domain.bank_notices.decide import MerchantRule, SalaryRule
from puro_pockets.services.records import LedgerStore, NewExpense, NewIncome, Operation


@dataclass(frozen=True)
class SourceRow:
    id: int
    bank: str
    kind: str
    last4: str
    pocket_id: int
    active: bool


@dataclass(frozen=True)
class RuleRow:
    id: int
    pattern: str
    category_id: int
    pocket_id: int | None
    active: bool


@dataclass(frozen=True)
class NewNotice:
    """Un aviso auténtico a guardar. Sin correo completo, titular ni enlaces (RN-73)."""

    bank: str
    notice_type: str | None  # None si no se reconoció el formato
    message_hash: str
    raw_sha256: str
    dedupe_key: str | None
    received_at: datetime
    occurred_at: datetime | None
    currency: str | None
    original_amount: int | None  # CRC: colones; USD: centavos
    merchant: str | None
    description: str | None
    source_id: int | None
    status: str
    reason: str | None


@dataclass(frozen=True)
class NoticeRow:
    id: int
    bank: str
    notice_type: str | None
    received_at: datetime
    occurred_at: datetime | None
    currency: str | None
    original_amount: int | None
    merchant: str | None
    description: str | None
    source_id: int | None
    status: str
    reason: str | None
    expense_id: int | None
    income_id: int | None
    resolved_at: datetime | None


class NoticeDuplicate(Exception):  # noqa: N818 - señal interna: la llave o el mensaje ya existían
    """RN-62: ya hay un aviso con ese identificador de mensaje o esa llave."""


class SourceTaken(Exception):  # noqa: N818 - señal interna
    """RN-65: la cuenta o tarjeta ya está asignada a una bolsa activa."""


class NoticesStore(LedgerStore, Protocol):
    # --- Configuración (RN-65, RN-66) ---

    def list_sources(self) -> list[SourceRow]: ...

    def add_source(
        self,
        bank: str,
        kind: str,
        last4: str,
        pocket_id: int,
        operation: Operation,
        respond: Callable[[int], dict],
    ) -> dict:
        """Si ya hay una fuente activa igual: `SourceTaken`."""
        ...

    def deactivate_source(
        self, source_id: int, at: datetime, operation: Operation, respond: Callable[[], dict]
    ) -> dict: ...

    def list_merchant_rules(self) -> list[RuleRow]: ...

    def add_merchant_rule(
        self,
        pattern: str,
        category_id: int,
        pocket_id: int | None,
        operation: Operation,
        respond: Callable[[int], dict],
    ) -> dict: ...

    def deactivate_merchant_rule(
        self, rule_id: int, at: datetime, operation: Operation, respond: Callable[[], dict]
    ) -> dict: ...

    def get_salary_rule(self) -> SalaryRule | None: ...

    def set_salary_rule(
        self, rule: SalaryRule | None, operation: Operation, respond: Callable[[], dict]
    ) -> dict:
        """Define la regla única, o la quita con None."""
        ...

    # --- Avisos ---

    def notice_exists(self, message_hash: str, dedupe_key: str | None) -> bool: ...

    def manual_expense_exists(self, amount_crc: int, day: date, pocket_id: int) -> bool:
        """RN-70: gasto vigente con ese monto en colones, fecha y bolsa que NO viene de un aviso."""
        ...

    def record_notice(
        self,
        notice: NewNotice,
        expense: NewExpense | None,
        income: NewIncome | None,
        operation: Operation,
    ) -> NoticeRow:
        """Guarda el aviso y, si trae movimiento, el gasto o extra pendiente, en UNA transacción
        (con la guardia de mes cerrado). Mensaje o llave repetidos: `NoticeDuplicate`, sin crear
        nada."""
        ...

    def get_notice(self, notice_id: int) -> NoticeRow | None: ...

    def list_notices(self, statuses: Sequence[str] | None, limit: int) -> list[NoticeRow]:
        """Los más recientes primero."""
        ...

    def resolve_notice(
        self,
        notice_id: int,
        status: str,
        at: datetime,
        expense: NewExpense | None,
        income: NewIncome | None,
        link_income_id: int | None,
        operation: Operation,
        respond: Callable[[int | None], dict],
    ) -> dict:
        """Pasa un aviso de `requiere_atencion` o `posible_salario` a `registrado` (con su
        movimiento o su vínculo) o `descartado`, atómico. Ya resuelto:
        `NoticeNotResolvable`."""
        ...


__all__ = [
    "MerchantRule",
    "NewNotice",
    "NoticeDuplicate",
    "NoticeRow",
    "NoticesStore",
    "RuleRow",
    "SourceRow",
    "SourceTaken",
]
