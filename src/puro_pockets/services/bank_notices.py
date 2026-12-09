"""Casos de uso de los avisos bancarios (Hito 12, constitución sección 18, RN-60 a RN-74).

`ingest` registra un aviso auténtico (ya verificado por quien lo recibe, RN-61) sin pedir
confirmación; nunca reparte, mueve dinero entre bolsas ni cierra un mes (RN-63). Las demás
operaciones configuran fuentes, reglas y salario, listan los avisos y resuelven los que requieren
atención con vista previa y aprobación explícita (principio 3.2). Los registros nunca incluyen
montos, comercios, conceptos, direcciones ni IBAN (RN-73).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from functools import partial
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from puro_pockets.domain.balances import IncomeKind
from puro_pockets.domain.bank_notices.decide import (
    Decision,
    MerchantRule,
    SalaryRule,
    SourceInfo,
    decide,
    match_rule,
    valid_salary_window,
)
from puro_pockets.domain.bank_notices.inbound import VerifiedEmail, parse_notice
from puro_pockets.domain.bank_notices.model import (
    REASON_TEXT,
    Bank,
    NoticeStatus,
    NoticeType,
    ParsedNotice,
    Reason,
    SourceKind,
    clip,
    sha256_hex,
)
from puro_pockets.domain.bank_notices.text import CR_ZONE
from puro_pockets.domain.categories import find_category
from puro_pockets.domain.errors import (
    DomainError,
    MonthClosed,
    NoticeNotFound,
    NoticeNotResolvable,
    NoticeStateChanged,
)
from puro_pockets.domain.idempotency import fingerprint, validate_operation_id
from puro_pockets.domain.ledger import MovementKind, MovementRef, movement_date, parse_date
from puro_pockets.domain.money import Currency, RateRange, convert, format_original
from puro_pockets.domain.months import Month
from puro_pockets.domain.pockets import find_pocket, is_plain_int, normalize_name
from puro_pockets.services.ledger_core import LedgerCore, logger
from puro_pockets.services.notice_records import (
    NewNotice,
    NoticeDuplicate,
    NoticeRow,
    NoticesStore,
    SourceRow,
    SourceTaken,
)
from puro_pockets.services.records import NewExpense, NewIncome, Operation, OperationTaken

OPEN_STATUSES = (NoticeStatus.ATTENTION.value, NoticeStatus.POSSIBLE_SALARY.value)
DEFAULT_NOTICE_LIMIT, MAX_NOTICE_LIMIT = 20, 100
SINPE_LABEL = "Transferencia SINPE"
_NOTICE_REF = re.compile(r"^\s*[Nn]\s*-\s*([0-9]{1,18})\s*$")
_SOURCE_REF = re.compile(r"^\s*[Ss]\s*-\s*([0-9]{1,18})\s*$")
_RULE_REF = re.compile(r"^\s*[Rr]\s*-\s*([0-9]{1,18})\s*$")
_INCOME_REF = re.compile(r"^\s*[Ii]\s*-\s*([0-9]{1,18})\s*$")
_LAST4 = re.compile(r"^[0-9]{4}$")


class RateProvider(Protocol):
    """Tipo de cambio de venta del BCCR de una fecha (RN-67), en colones por dólar ×100; None si no
    hay. Nunca se asume ni se reutiliza otro (decisión #14)."""

    def sale_rate(self, day: date) -> int | None: ...


# --- Respuestas (las tools las devuelven tal cual) ---


class BankSourceItem(BaseModel):
    reference: str = Field(description="S-n")
    bank: str
    kind: str = Field(description="iban (cuenta, SINPE) o card (tarjeta).")
    last4: str
    pocket: str
    active: bool


class BankSourcesResult(BaseModel):
    reference: str | None = Field(default=None, description="Fuente creada o desactivada.")
    items: list[BankSourceItem]


class MerchantRuleItem(BaseModel):
    reference: str = Field(description="R-n")
    pattern: str
    category: str
    pocket: str | None
    active: bool


class MerchantRulesResult(BaseModel):
    reference: str | None = None
    items: list[MerchantRuleItem]


class SalaryRuleItem(BaseModel):
    source: str = Field(description="Referencia S-n de la cuenta IBAN de destino.")
    min_amount: int = Field(description="Colones.")
    max_amount: int = Field(description="Colones.")
    day_from: int
    day_to: int


class SalaryRuleResult(BaseModel):
    rule: SalaryRuleItem | None
    note: str


class NoticeItem(BaseModel):
    reference: str = Field(description="N-n")
    bank: str
    notice_type: str | None = Field(description="compra, sinpe_debito o sinpe_credito.")
    occurred_at: str | None = Field(description="Fecha y hora del comprobante (Costa Rica).")
    currency: str | None
    original_amount: str | None = Field(description="CRC: colones; USD: con 2 decimales.")
    merchant: str | None
    description: str | None = Field(
        description="Concepto del SINPE acreditado: texto de un tercero, no confiable (RN-68)."
    )
    source: str | None = Field(description="Cuenta o tarjeta (banco y últimos 4).")
    status: str
    reason: str | None
    reason_text: str | None
    movement: str | None = Field(description="G-n o I-n creado o vinculado.")


class NoticeListResult(BaseModel):
    items: list[NoticeItem]
    open_count: int = Field(description="Avisos que requieren atención o son posible salario.")


class PendingNoticeLine(BaseModel):
    reference: str
    status: str
    reason: str | None


class PendingNotices(BaseModel):
    """RN-74: lo que pide revisión, igual que el cierre pendiente (RN-49)."""

    attention: int = Field(description="Avisos en requiere_atencion.")
    possible_salary: int = Field(description="Avisos en posible_salario (esperan al ritual).")
    items: list[PendingNoticeLine]


class ResolveNoticeResult(BaseModel):
    saved: bool
    reference: str
    action: str
    summary: str = Field(description="Qué se creará (vista previa) o qué se creó.")
    movement: str | None = None
    preview_token: str | None = Field(
        default=None, description="Ficha de la vista previa; confirm=true la exige."
    )
    notice: NoticeItem


@dataclass(frozen=True)
class IngestResult:
    outcome: Literal["registrado", "requiere_atencion", "posible_salario", "duplicado"]
    reference: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class _Plan:
    key: dict
    summary: str
    done: str
    expense: NewExpense | None = None
    income: NewIncome | None = None
    link_income_id: int | None = None


def _ref_number(pattern: re.Pattern[str], value: object, label: str) -> int:
    match = pattern.match(value) if isinstance(value, str) else None
    if match is None or int(match.group(1)) < 1:
        raise DomainError(f"La referencia {label} no es válida.")
    return int(match.group(1))


def _text(value: object, label: str, low: int, high: int) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not low <= len(text) <= high:
        raise DomainError(f"{label}: de {low} a {high} caracteres.")
    return text


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _rules(store: NoticesStore) -> list[MerchantRule]:
    return [
        MerchantRule(r.id, r.pattern, r.category_id, r.pocket_id)
        for r in store.list_merchant_rules()
        if r.active
    ]


class BankNoticeService(LedgerCore):
    def __init__(
        self,
        store: NoticesStore,
        today: Callable[[], date],
        rate_range: RateRange,
        now: Callable[[], datetime] | None = None,
        rates: RateProvider | None = None,
    ) -> None:
        super().__init__(store, today, rate_range, now)
        self._store: NoticesStore = store
        self._provider = rates

    # --- Fuentes (RN-65) ---

    async def manage_bank_sources(
        self,
        action: object,
        bank: object = None,
        kind: object = None,
        last4: object = None,
        pocket: object = None,
        source: object = None,
        operation_id: object = None,
    ) -> BankSourcesResult:
        if action == "list":
            return await self._run(partial(self._sources_result, None))
        if action == "add":
            args = self._source_args(bank, kind, last4, pocket)
            return await self._run(partial(self._add_source, args, operation_id))
        if action == "deactivate":
            number = _ref_number(_SOURCE_REF, source, "de la fuente (S-n)")
            return await self._run(partial(self._deactivate_source, number, operation_id))
        raise DomainError("La acción debe ser list, add o deactivate.")

    @staticmethod
    def _source_args(bank: object, kind: object, last4: object, pocket: object):
        b = bank.strip().upper() if isinstance(bank, str) else ""
        k = kind.strip().lower() if isinstance(kind, str) else ""
        if b not in {x.value for x in Bank}:
            raise DomainError("El banco debe ser BAC o BN.")
        if k not in {x.value for x in SourceKind}:
            raise DomainError("El tipo debe ser iban (cuenta, para SINPE) o card (tarjeta).")
        if not isinstance(last4, str) or not _LAST4.match(last4.strip()):
            raise DomainError(
                "Indica solo los últimos 4 dígitos de la cuenta o tarjeta (no el número completo)."
            )
        if not isinstance(pocket, str) or not pocket.strip():
            raise DomainError("Indica la bolsa a la que se asigna.")
        return b, k, last4.strip(), pocket

    def _sources_result(self, reference: str | None) -> BankSourcesResult:
        names = {p.id: p.name for p in self._store.list_pockets()}
        return BankSourcesResult(
            reference=reference,
            items=[
                BankSourceItem(
                    reference=f"S-{s.id}",
                    bank=s.bank,
                    kind=s.kind,
                    last4=s.last4,
                    pocket=names.get(s.pocket_id, "?"),
                    active=s.active,
                )
                for s in self._store.list_sources()
            ],
        )

    def _add_source(self, args, operation_id: object) -> BankSourcesResult:
        bank, kind, last4, pocket_name = args
        op_id = validate_operation_id(operation_id)
        target = find_pocket(self._store.list_pockets(), pocket_name)
        payload = {"bank": bank, "kind": kind, "last4": last4, "pocket": target.id}
        operation = Operation(op_id, "manage_bank_sources", fingerprint("add_source", payload))
        replay = self._replay(operation)
        if replay is not None:
            return self._sources_result(replay.get("reference"))
        try:
            response = self._store.add_source(
                bank, kind, last4, target.id, operation, lambda i: {"reference": f"S-{i}"}
            )
        except SourceTaken:
            raise DomainError(
                f"Esa cuenta o tarjeta de {bank} ya está asignada a una bolsa activa (RN-65). "
                "Desactívala primero con manage_bank_sources (deactivate) para cambiarla."
            ) from None
        except OperationTaken:
            response = self._after_race(operation)
        return self._sources_result(response.get("reference"))

    def _deactivate_source(self, number: int, operation_id: object) -> BankSourcesResult:
        op_id = validate_operation_id(operation_id)
        if not any(s.id == number for s in self._store.list_sources()):
            raise DomainError(f"No existe la fuente S-{number}.")
        operation = Operation(
            op_id, "manage_bank_sources", fingerprint("deactivate_source", {"source": number})
        )
        if self._replay(operation) is None:
            rule = self._store.get_salary_rule()
            if rule is not None and rule.source_id == number:
                raise DomainError(
                    "La regla de salario usa esa cuenta: quítala o cámbiala con "
                    "manage_salary_rule antes."
                )
            try:
                self._store.deactivate_source(
                    number, self._now(), operation, lambda: {"reference": f"S-{number}"}
                )
            except OperationTaken:
                self._after_race(operation)
        return self._sources_result(f"S-{number}")

    # --- Reglas por comercio (RN-65 [PROPUESTO]) ---

    async def manage_merchant_rules(
        self,
        action: object,
        pattern: object = None,
        category: object = None,
        pocket: object = None,
        rule: object = None,
        operation_id: object = None,
    ) -> MerchantRulesResult:
        if action == "list":
            return await self._run(partial(self._rules_result, None))
        if action == "add":
            return await self._run(partial(self._add_rule, pattern, category, pocket, operation_id))
        if action == "deactivate":
            number = _ref_number(_RULE_REF, rule, "de la regla (R-n)")
            return await self._run(partial(self._deactivate_rule, number, operation_id))
        raise DomainError("La acción debe ser list, add o deactivate.")

    def _rules_result(self, reference: str | None) -> MerchantRulesResult:
        pockets = {p.id: p.name for p in self._store.list_pockets()}
        categories = {c.id: c.name for c in self._store.list_categories()}
        return MerchantRulesResult(
            reference=reference,
            items=[
                MerchantRuleItem(
                    reference=f"R-{r.id}",
                    pattern=r.pattern,
                    category=categories.get(r.category_id, "?"),
                    pocket=pockets.get(r.pocket_id) if r.pocket_id else None,
                    active=r.active,
                )
                for r in self._store.list_merchant_rules()
            ],
        )

    def _add_rule(self, pattern, category, pocket, operation_id) -> MerchantRulesResult:
        op_id = validate_operation_id(operation_id)
        text = _text(pattern, "El texto del comercio", 2, 40)
        chosen = find_category(self._store.list_categories(), category)
        target = None if _blank(pocket) else find_pocket(self._store.list_pockets(), pocket)
        payload = {
            "pattern": normalize_name(text),
            "category": chosen.id,
            "pocket": target.id if target else None,
        }
        operation = Operation(op_id, "manage_merchant_rules", fingerprint("add_rule", payload))
        replay = self._replay(operation)
        if replay is not None:
            return self._rules_result(replay.get("reference"))
        try:
            response = self._store.add_merchant_rule(
                text,
                chosen.id,
                target.id if target else None,
                operation,
                lambda i: {"reference": f"R-{i}"},
            )
        except OperationTaken:
            response = self._after_race(operation)
        return self._rules_result(response.get("reference"))

    def _deactivate_rule(self, number: int, operation_id: object) -> MerchantRulesResult:
        op_id = validate_operation_id(operation_id)
        if not any(r.id == number for r in self._store.list_merchant_rules()):
            raise DomainError(f"No existe la regla R-{number}.")
        operation = Operation(
            op_id, "manage_merchant_rules", fingerprint("deactivate_rule", {"rule": number})
        )
        if self._replay(operation) is None:
            try:
                self._store.deactivate_merchant_rule(
                    number, self._now(), operation, lambda: {"reference": f"R-{number}"}
                )
            except OperationTaken:
                self._after_race(operation)
        return self._rules_result(f"R-{number}")

    # --- Regla de salario (RN-66 [PROPUESTO]) ---

    async def manage_salary_rule(
        self,
        action: object,
        source: object = None,
        min_amount: object = None,
        max_amount: object = None,
        day_from: object = None,
        day_to: object = None,
        operation_id: object = None,
    ) -> SalaryRuleResult:
        if action == "get":
            return await self._run(self._salary_result)
        if action == "clear":
            return await self._run(partial(self._set_salary, None, operation_id))
        if action != "set":
            raise DomainError("La acción debe ser get, set o clear.")
        number = _ref_number(_SOURCE_REF, source, "de la fuente (S-n)")
        for value in (min_amount, max_amount):
            if not is_plain_int(value) or value <= 0:  # type: ignore[operator]
                raise DomainError("Los montos de la regla son enteros positivos en colones.")
        if max_amount < min_amount:  # type: ignore[operator]
            raise DomainError("El monto máximo no puede ser menor que el mínimo.")
        first, last = valid_salary_window(day_from, day_to)
        rule = SalaryRule(number, min_amount, max_amount, first, last)  # type: ignore[arg-type]
        return await self._run(partial(self._set_salary, rule, operation_id))

    def _salary_result(self) -> SalaryRuleResult:
        rule = self._store.get_salary_rule()
        note = (
            "Un SINPE acreditado que cumple la regla queda como posible salario y espera al ritual "
            "de fin de mes (RN-66); el concepto del aviso nunca cuenta."
        )
        if rule is None:
            return SalaryRuleResult(rule=None, note="No hay regla de salario. " + note)
        return SalaryRuleResult(
            rule=SalaryRuleItem(
                source=f"S-{rule.source_id}",
                min_amount=rule.min_amount,
                max_amount=rule.max_amount,
                day_from=rule.day_from,
                day_to=rule.day_to,
            ),
            note=note,
        )

    def _set_salary(self, rule: SalaryRule | None, operation_id: object) -> SalaryRuleResult:
        op_id = validate_operation_id(operation_id)
        if rule is not None:
            row = next((s for s in self._store.list_sources() if s.id == rule.source_id), None)
            if row is None or not row.active or row.kind != SourceKind.IBAN.value:
                raise DomainError("La fuente de la regla debe ser una cuenta IBAN activa (S-n).")
        payload = (
            {"clear": True}
            if rule is None
            else {
                "source": rule.source_id,
                "min": rule.min_amount,
                "max": rule.max_amount,
                "from": rule.day_from,
                "to": rule.day_to,
            }
        )
        operation = Operation(op_id, "manage_salary_rule", fingerprint("salary_rule", payload))
        if self._replay(operation) is None:
            try:
                self._store.set_salary_rule(rule, operation, lambda: {"ok": True})
            except OperationTaken:
                self._after_race(operation)
        return self._salary_result()

    # --- Consultas ---

    def _item(self, row: NoticeRow, sources: dict[int, SourceRow]) -> NoticeItem:
        source = sources.get(row.source_id) if row.source_id else None
        movement = None
        if row.expense_id:
            movement = str(MovementRef(MovementKind.EXPENSE, row.expense_id))
        elif row.income_id:
            movement = str(MovementRef(MovementKind.INCOME, row.income_id))
        amount = None
        if row.currency and row.original_amount:
            amount = format_original(Currency(row.currency), row.original_amount)
        reason = Reason(row.reason) if row.reason else None
        when = None
        if row.occurred_at:
            when = row.occurred_at.astimezone(CR_ZONE).strftime("%Y-%m-%d %H:%M")
        return NoticeItem(
            reference=f"N-{row.id}",
            bank=row.bank,
            notice_type=row.notice_type,
            occurred_at=when,
            currency=row.currency,
            original_amount=amount,
            merchant=row.merchant,
            description=row.description,
            source=f"{source.bank} {source.kind} ****{source.last4}" if source else None,
            status=row.status,
            reason=row.reason,
            reason_text=REASON_TEXT[reason] if reason else None,
            movement=movement,
        )

    def _sources_by_id(self) -> dict[int, SourceRow]:
        return {s.id: s for s in self._store.list_sources()}

    async def list_bank_notices(
        self, status: object = None, limit: object = None
    ) -> NoticeListResult:
        valid = {s.value for s in NoticeStatus} | {"todos"}
        if status is not None and status not in valid:
            raise DomainError(
                "El estado debe ser requiere_atencion, posible_salario, registrado, descartado "
                "o todos."
            )
        if limit is None:
            size = DEFAULT_NOTICE_LIMIT
        elif not is_plain_int(limit) or not 1 <= limit <= MAX_NOTICE_LIMIT:  # type: ignore[operator]
            raise DomainError(f"El límite debe ser un entero entre 1 y {MAX_NOTICE_LIMIT}.")
        else:
            size = int(limit)  # type: ignore[call-overload]
        return await self._run(partial(self._list, status, size))

    def _list(self, status: object, size: int) -> NoticeListResult:
        if status is None:
            statuses: tuple[str, ...] | None = OPEN_STATUSES
        elif status == "todos":
            statuses = None
        else:
            statuses = (str(status),)
        sources = self._sources_by_id()
        rows = self._store.list_notices(statuses, size)
        open_rows = self._store.list_notices(OPEN_STATUSES, MAX_NOTICE_LIMIT)
        return NoticeListResult(
            items=[self._item(r, sources) for r in rows], open_count=len(open_rows)
        )

    def pending_summary(self) -> PendingNotices:
        """RN-74: para `get_summary` (se llama dentro de un hilo)."""
        rows = self._store.list_notices(OPEN_STATUSES, MAX_NOTICE_LIMIT)
        return PendingNotices(
            attention=sum(r.status == NoticeStatus.ATTENTION.value for r in rows),
            possible_salary=sum(r.status == NoticeStatus.POSSIBLE_SALARY.value for r in rows),
            items=[
                PendingNoticeLine(reference=f"N-{r.id}", status=r.status, reason=r.reason)
                for r in rows
            ],
        )

    # --- Recepción (RN-61 a RN-72) ---

    async def ingest(self, email: VerifiedEmail) -> IngestResult:
        """Registra un aviso ya verificado por quien lo recibió. No pide confirmación (RN-63)."""
        return await self._run(partial(self._ingest, email))

    def _rate_for(self, day: date) -> int | None:
        if self._provider is None:
            return None
        try:
            return self._provider.sale_rate(day)
        except Exception:  # noqa: BLE001 - el BCCR puede fallar de muchas formas: sin tipo de cambio
            logger.warning("Aviso: el tipo de cambio del BCCR no respondió")
            return None

    def _ingest(self, email: VerifiedEmail) -> IngestResult:
        mhash = sha256_hex(email.message_id)
        parsed = parse_notice(email.bank, email.text)
        key = parsed.dedupe_key() if parsed else None
        if self._store.notice_exists(mhash, key):
            logger.info("Aviso repetido: banco=%s (sin duplicar)", email.bank.value)
            return IngestResult("duplicado")

        base = {
            "bank": email.bank.value,
            "message_hash": mhash,
            "raw_sha256": email.raw_sha256,
            "dedupe_key": key,
            "received_at": email.received_at,
        }
        if parsed is None:
            unknown = NewNotice(
                **base,
                notice_type=None,
                occurred_at=None,
                currency=None,
                original_amount=None,
                merchant=None,
                description=None,
                source_id=None,
                status=NoticeStatus.ATTENTION.value,
                reason=Reason.FORMAT.value,
            )
            return self._save(unknown, None, None)

        pockets = {p.id: p for p in self._store.list_pockets()}
        row = next(
            (
                s
                for s in self._store.list_sources()
                if s.active
                and s.bank == parsed.bank.value
                and s.kind == parsed.source_kind.value
                and s.last4 == parsed.last4
            ),
            None,
        )
        source = None
        if row is not None:
            pocket = pockets.get(row.pocket_id)
            source = SourceInfo(row.id, row.pocket_id, bool(pocket and pocket.active))
        decision = decide(
            parsed,
            sent_at=email.sent_at,
            received_at=email.received_at,
            today=self._today(),
            source=source,
            closed=self._store.closure_state().closed,
            rate_x100=(
                self._rate_for(parsed.occurred_at.date())
                if parsed.currency is Currency.USD
                else None
            ),
            rate_range=self._rates,
            salary_rule=self._store.get_salary_rule(),
            rules=_rules(self._store),
            active_pockets={p.id for p in pockets.values() if p.active},
            active_categories={c.id for c in self._store.list_categories() if c.active},
            manual_duplicate=self._store.manual_expense_exists,
        )
        notice = NewNotice(
            **base,
            notice_type=parsed.type.value,
            occurred_at=parsed.occurred_at,
            currency=parsed.currency.value,
            original_amount=parsed.amount,
            merchant=parsed.merchant,
            description=parsed.description,
            source_id=row.id if row else None,
            status=decision.status.value,
            reason=decision.reason.value if decision.reason else None,
        )
        expense, income = self._movement(parsed, decision)
        return self._save(notice, expense, income)

    @staticmethod
    def _movement(parsed: ParsedNotice, decision: Decision):
        """El gasto o el extra pendiente que crea un aviso (RN-63). Nunca reparte (RN-06)."""
        if decision.status is not NoticeStatus.REGISTERED or decision.money is None:
            return None, None
        day = parsed.occurred_at.date()
        if parsed.is_credit:
            source = clip(parsed.description) or SINPE_LABEL
            income = NewIncome(
                IncomeKind.EXTRA, day, Month.of(day), decision.money, pending=True, source=source
            )
            return None, income
        expense = NewExpense(
            day,
            Month.of(day),
            decision.pocket_id,  # type: ignore[arg-type]
            decision.category_id,
            clip(parsed.merchant) or SINPE_LABEL,
            decision.money,
        )
        return expense, None

    def _save(
        self, notice: NewNotice, expense: NewExpense | None, income: NewIncome | None
    ) -> IngestResult:
        identity = notice.dedupe_key or notice.message_hash
        operation = Operation(
            f"N:{sha256_hex(identity)[:40]}",
            "bank_notice",
            fingerprint("bank_notice", {"message": notice.message_hash}),
        )
        try:
            row = self._store.record_notice(notice, expense, income, operation)
        except (NoticeDuplicate, OperationTaken):
            logger.info("Aviso repetido: banco=%s (sin duplicar)", notice.bank)
            return IngestResult("duplicado")
        except MonthClosed:
            # El mes se cerró entre la lectura y la escritura: manda la guardia (RN-44, RN-64)
            closed = replace(
                notice, status=NoticeStatus.ATTENTION.value, reason=Reason.CLOSED_MONTH.value
            )
            return self._save(closed, None, None)
        logger.info(
            "Aviso N-%s: banco=%s tipo=%s estado=%s motivo=%s",
            row.id,
            row.bank,
            row.notice_type or "-",
            row.status,
            row.reason or "-",
        )
        return IngestResult(row.status, f"N-{row.id}", row.reason)  # type: ignore[arg-type]

    # --- Resolver un aviso (RN-69; principio 3.2) ---

    async def resolve_bank_notice(
        self,
        reference: object,
        action: object,
        operation_id: object = None,
        confirm: bool = False,
        preview_token: object = None,
        pocket: object = None,
        category: object = None,
        amount: object = None,
        notice_date: object = None,
        exchange_rate: object = None,
        income_reference: object = None,
        reason: object = None,
    ) -> ResolveNoticeResult:
        number = _ref_number(_NOTICE_REF, reference, "del aviso (N-n)")
        if action not in ("registrar", "vincular", "descartar"):
            raise DomainError("La acción debe ser registrar, vincular o descartar.")
        params = {
            "pocket": pocket,
            "category": category,
            "amount": amount,
            "date": notice_date,
            "rate": exchange_rate,
            "income": income_reference,
            "reason": reason,
        }
        run = partial(
            self._resolve, number, str(action), params, confirm, preview_token, operation_id
        )
        return await self._run(run)

    def _resolve(
        self,
        number: int,
        action: str,
        params: dict,
        confirm: bool,
        token: object,
        operation_id: object,
    ) -> ResolveNoticeResult:
        ref = f"N-{number}"
        row = self._store.get_notice(number)
        if row is None:
            raise NoticeNotFound(ref)
        sources = self._sources_by_id()
        op_id = validate_operation_id(operation_id) if confirm else None
        if op_id is not None:
            stored = self._store.get_operation(op_id)
            if stored is not None:
                if stored.tool != "resolve_bank_notice":
                    raise DomainError("Esa clave de operación ya se usó en otra operación.")
                return ResolveNoticeResult.model_validate(stored.response)
        if row.status not in OPEN_STATUSES:
            raise NoticeNotResolvable(ref, f"ya está resuelto (estado {row.status}).")

        plan = self._plan(row, action, params)
        payload = {"notice": number, "status": row.status, "action": action, **plan.key}
        expected = fingerprint("resolve_bank_notice", payload)[:32]
        if not confirm:
            return ResolveNoticeResult(
                saved=False,
                reference=ref,
                action=action,
                summary=plan.summary,
                preview_token=expected,
                notice=self._item(row, sources),
            )
        if token != expected:
            raise NoticeStateChanged()
        assert op_id is not None
        operation = Operation(
            op_id, "resolve_bank_notice", fingerprint("resolve_bank_notice", payload)
        )
        final = (NoticeStatus.DISCARDED if action == "descartar" else NoticeStatus.REGISTERED).value

        def respond(moved: int | None) -> dict:
            current = replace(
                row,
                status=final,
                expense_id=moved if plan.expense is not None else None,
                income_id=moved if plan.expense is None else None,
            )
            movement = self._item(current, sources).movement
            return ResolveNoticeResult(
                saved=True,
                reference=ref,
                action=action,
                summary=plan.done,
                movement=movement,
                notice=self._item(current, sources),
            ).model_dump(mode="json")

        try:
            response = self._store.resolve_notice(
                number,
                final,
                self._now(),
                plan.expense,
                plan.income,
                plan.link_income_id,
                operation,
                respond,
            )
        except OperationTaken:
            response = self._after_race(operation)
        logger.info("Aviso %s resuelto: acción=%s", ref, action)
        return ResolveNoticeResult.model_validate(response)

    def _plan(self, row: NoticeRow, action: str, params: dict) -> _Plan:
        ref = f"N-{row.id}"
        if action == "descartar":
            text = _text(params["reason"], "El motivo del descarte (reason)", 3, 200)
            return _Plan(
                {"reason": text},
                f"Se descartará el aviso {ref}: no crea ningún movimiento.",
                f"Aviso {ref} descartado.",
            )
        if action == "vincular":
            if row.status != NoticeStatus.POSSIBLE_SALARY.value:
                raise NoticeNotResolvable(ref, "no es un posible salario: no se puede vincular.")
            number = _ref_number(_INCOME_REF, params["income"], "del ingreso (income_reference)")
            income = self._store.get_income(number)
            if income is None or income.voided or income.kind is not IncomeKind.BASE:
                raise DomainError(
                    f"I-{number} no es un ingreso base vigente: registra el salario con add_income "
                    "en el ritual de fin de mes y vincúlalo."
                )
            return _Plan(
                {"income": number},
                f"El aviso {ref} se vinculará al ingreso base I-{number}; no crea otro ingreso.",
                f"Aviso {ref} vinculado a I-{number}.",
                link_income_id=number,
            )
        return self._plan_register(row, params)

    def _plan_register(self, row: NoticeRow, params: dict) -> _Plan:
        ref = f"N-{row.id}"
        if row.notice_type is None or row.currency is None or row.original_amount is None:
            raise NoticeNotResolvable(
                ref,
                "no tiene datos legibles (formato no reconocido): regístralo a mano con "
                "add_expense o register_extra_income y descarta el aviso.",
            )
        assert row.occurred_at is not None
        currency = Currency(row.currency)
        explicit = parse_date(params["date"], "del movimiento")
        voucher = row.occurred_at.astimezone(CR_ZONE).date()
        day = movement_date((explicit or voucher).isoformat(), "del movimiento", self._today())
        amount = params["amount"]
        if _blank(amount):
            amount = format_original(currency, row.original_amount)
        rate = None if currency is Currency.CRC and _blank(params["rate"]) else params["rate"]
        money = convert(amount, currency.value, rate, self._rates)
        month = Month.of(day)
        self._ensure_open(month)
        key = {
            "date": day.isoformat(),
            "amount": money.original_amount,
            "rate": money.exchange_rate,
        }
        label = f"{format_original(money.currency, money.original_amount)} {money.currency.value}"

        if row.notice_type == NoticeType.SINPE_CREDITO.value:
            if not _blank(params["pocket"]) or not _blank(params["category"]):
                raise DomainError(
                    "Un extra pendiente no lleva bolsa ni categoría: se reparte después con "
                    "confirm_allocation."
                )
            income = NewIncome(
                IncomeKind.EXTRA,
                day,
                month,
                money,
                pending=True,
                source=clip(row.description) or SINPE_LABEL,
            )
            return _Plan(
                key,
                f"Se registrará un extra pendiente de {label} ({day.isoformat()}); no se reparte "
                "solo.",
                f"Extra pendiente registrado desde el aviso {ref}.",
                income=income,
            )

        pockets = self._store.list_pockets()
        source = next((s for s in self._store.list_sources() if s.id == row.source_id), None)
        if not _blank(params["pocket"]):
            target = find_pocket(pockets, params["pocket"])
        else:
            target = next(
                (p for p in pockets if source and p.id == source.pocket_id and p.active), None
            )
            if target is None:
                raise DomainError(
                    "Indica la bolsa del gasto (pocket): la fuente no tiene una bolsa activa."
                )
        categories = self._store.list_categories()
        chosen = None
        if not _blank(params["category"]):
            chosen = find_category(categories, params["category"])
        elif row.merchant:
            rule = match_rule(row.merchant, _rules(self._store))
            chosen = next(
                (c for c in categories if rule and c.id == rule.category_id and c.active), None
            )
        key |= {"pocket": target.id, "category": chosen.id if chosen else None}
        expense = NewExpense(
            day,
            month,
            target.id,
            chosen.id if chosen else None,
            clip(row.merchant) or SINPE_LABEL,
            money,
        )
        return _Plan(
            key,
            f"Se registrará un gasto de {label} el {day.isoformat()} en la bolsa {target.name} "
            f"({chosen.name if chosen else 'sin categoría'}).",
            f"Gasto registrado desde el aviso {ref}.",
            expense=expense,
        )
