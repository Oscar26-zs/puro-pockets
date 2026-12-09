"""Qué hacer con un aviso auténtico (RN-63 a RN-72). Pura: el servicio le da lo leído.

Orden fijo (cada paso corta): datos válidos → antigüedad → fuente → bolsa archivada →
mes cerrado → tipo de cambio (USD) → posible duplicado (solo gastos) → posible salario (solo
créditos) → registrar.
El concepto de un SINPE nunca decide nada (RN-68).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from puro_pockets.domain.bank_notices.model import NoticeStatus, ParsedNotice, Reason
from puro_pockets.domain.bank_notices.text import fold
from puro_pockets.domain.closures import ClosedMonths, is_closed
from puro_pockets.domain.errors import DomainError
from puro_pockets.domain.money import Converted, Currency, RateRange, to_crc
from puro_pockets.domain.months import Month

MAX_AGE = timedelta(days=7)  # RN-72 [PROPUESTO]


@dataclass(frozen=True)
class SourceInfo:
    id: int
    pocket_id: int
    pocket_active: bool


@dataclass(frozen=True)
class MerchantRule:
    id: int
    pattern: str
    category_id: int
    pocket_id: int | None


@dataclass(frozen=True)
class SalaryRule:
    source_id: int
    min_amount: int
    max_amount: int
    day_from: int
    day_to: int

    def matches(self, source_id: int, amount_crc: int, day: date) -> bool:
        """RN-66: cuenta de destino, rango de monto y ventana de días (cruza el fin de mes)."""
        if source_id != self.source_id or not self.min_amount <= amount_crc <= self.max_amount:
            return False
        if self.day_from <= self.day_to:
            return self.day_from <= day.day <= self.day_to
        return day.day >= self.day_from or day.day <= self.day_to


@dataclass(frozen=True)
class Decision:
    status: NoticeStatus
    reason: Reason | None = None
    pocket_id: int | None = None
    category_id: int | None = None
    money: Converted | None = None


def attention(reason: Reason) -> Decision:
    return Decision(NoticeStatus.ATTENTION, reason)


def match_rule(merchant: str | None, rules: list[MerchantRule]) -> MerchantRule | None:
    """RN-65 [PROPUESTO]: la primera regla (por id) cuyo texto está contenido en el comercio."""
    if not merchant:
        return None
    text = fold(merchant)
    return next((r for r in sorted(rules, key=lambda r: r.id) if fold(r.pattern) in text), None)


def valid_salary_window(day_from: object, day_to: object) -> tuple[int, int]:
    for day in (day_from, day_to):
        if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 31:
            raise DomainError("Los días de la regla de salario deben ser enteros entre 1 y 31.")
    return day_from, day_to  # type: ignore[return-value]


def decide(
    notice: ParsedNotice,
    *,
    sent_at: datetime | None,
    received_at: datetime,
    today: date,
    source: SourceInfo | None,
    closed: ClosedMonths,
    rate_x100: int | None,
    rate_range: RateRange,
    salary_rule: SalaryRule | None,
    rules: list[MerchantRule],
    active_pockets: set[int],
    active_categories: set[int],
    manual_duplicate: Callable[[int, date, int], bool],
) -> Decision:
    day = notice.occurred_at.date()
    if notice.amount <= 0 or day > today or sent_at is None:
        return attention(Reason.INVALID_DATA)
    if received_at - sent_at > MAX_AGE:
        return attention(Reason.TOO_OLD)
    if source is None:
        return attention(Reason.UNKNOWN_SOURCE)
    if not source.pocket_active:
        return attention(Reason.ARCHIVED_POCKET)
    if is_closed(Month.of(day), closed):
        return attention(Reason.CLOSED_MONTH)

    if notice.currency is Currency.USD:
        if rate_x100 is None:
            return attention(Reason.NO_EXCHANGE_RATE)
        try:
            rate_range.check(rate_x100)
        except DomainError:
            return attention(Reason.NO_EXCHANGE_RATE)
        crc = to_crc(notice.amount, rate_x100)
        if crc <= 0:
            return attention(Reason.INVALID_DATA)
        money = Converted(Currency.USD, notice.amount, rate_x100, crc)
    else:
        money = Converted(Currency.CRC, notice.amount, None, notice.amount)

    if notice.is_credit:
        if salary_rule is not None and salary_rule.matches(source.id, money.amount_crc, day):
            return Decision(NoticeStatus.POSSIBLE_SALARY, money=money)
        return Decision(NoticeStatus.REGISTERED, money=money)

    rule = match_rule(notice.merchant, rules)
    pocket_id = source.pocket_id
    category_id = None
    if rule is not None:
        if rule.category_id in active_categories:
            category_id = rule.category_id
        if rule.pocket_id is not None and rule.pocket_id in active_pockets:
            pocket_id = rule.pocket_id
    if manual_duplicate(money.amount_crc, day, pocket_id):
        return attention(Reason.POSSIBLE_DUPLICATE)
    return Decision(
        NoticeStatus.REGISTERED, pocket_id=pocket_id, category_id=category_id, money=money
    )
