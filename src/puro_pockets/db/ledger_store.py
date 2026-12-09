"""Almacén SQL de movimientos: salario, gastos, anulación, categorías y clave de operación (Hito 5);
extras pendientes y su reparto, gastos fijos y sus pagos (Hito 6); bolsas nuevas y archivadas con su
reajuste de porcentajes, y metas (Hito 7); transferencias entre bolsas (Hito 8). Toda operación que
sube un saldo evalúa las metas en su transacción (`_settle_goals`, RN-24).

Toda escritura que toca un mes llama primero a `_guard_months` (Hito 9): espera a un cierre en
curso y rechaza los meses cerrados con la única regla de `domain.closures`. `record_closure` toma el
bloqueo de cierres en exclusivo y después bloquea las bolsas: el orden "guardia, bolsas, filas" es
el mismo en todas las rutas, así no hay interbloqueos.

Las transferencias y el archivado bloquean las bolsas que tocan (`SELECT … FOR UPDATE`, en orden de
id) y vuelven a validar dentro de la transacción: dos transferencias simultáneas no sobregiran el
origen (RN-42) y una bolsa no queda archivada con dinero (RN-18).

Cada escritura guarda el cambio y su clave de operación en una sola transacción (principio 3.6). Si
otra llamada simultánea guardó la misma clave primero, la PK de `idempotency_keys` lo detecta: se
revierte todo y se lanza `OperationTaken` para que el servicio devuelva el resultado guardado.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime

from sqlalchemy import Connection, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from puro_pockets.db.budget_store import (
    CLOSURE_LOCK_NS,
    LIVE_EXPENSE,
    LIVE_INCOME,
    SqlBudgetStore,
    budget_month_allocations,
    categories,
    closure_adjustments,
    constraint_name,
    expenses,
    idempotency_keys,
    income_allocations,
    incomes,
    insert_lines,
    month_closures,
    pockets,
    recurring_expense_amounts,
    recurring_expenses,
    savings_goals,
    transfers,
)
from puro_pockets.domain.balances import AllocationEntry, ExpenseEntry, IncomeKind
from puro_pockets.domain.categories import Category
from puro_pockets.domain.closures import ClosureState
from puro_pockets.domain.errors import (
    AlreadyVoided,
    CategoryAlreadyExists,
    ExtraAlreadyDistributed,
    GoalAlreadyActive,
    MovementNotFound,
    MovementVoided,
    PocketAlreadyExists,
    RecurringAlreadyPaid,
    RecurringNameTaken,
)
from puro_pockets.domain.goals import Goal, GoalStatus
from puro_pockets.domain.ledger import MovementKind, MovementRef
from puro_pockets.domain.money import Currency
from puro_pockets.domain.months import Month
from puro_pockets.domain.pockets import Behavior, Pocket
from puro_pockets.domain.recurring import RecurringRef, RecurringTemplate
from puro_pockets.domain.transfers import TransferReason
from puro_pockets.services.budget import AllocationLine
from puro_pockets.services.records import (
    ClosureAdjustmentRow,
    ClosureSnapshot,
    ClosureWrite,
    ExpenseRow,
    GoalChange,
    IncomeRow,
    LedgerSnapshot,
    NewExpense,
    NewGoal,
    NewIncome,
    NewPocket,
    NewRecurring,
    NewTransfer,
    Operation,
    OperationTaken,
    RecurringChange,
    StoredOperation,
    TransferRow,
)

OPERATION_PK = "idempotency_keys_pkey"
CATEGORY_NAME_INDEX = "ux_categories_name_ci"
PAYMENT_INDEX = "ux_expenses_recurring_month"
RECURRING_NAME_INDEX = "ux_recurring_expenses_name_active"
POCKET_NAME_INDEX = "ux_pockets_name_ci"
ACTIVE_GOAL_INDEX = "ux_savings_goals_active_pocket"


def _income_row(r) -> IncomeRow:
    return IncomeRow(
        r.id,
        IncomeKind(r.kind),
        r.income_date,
        Month.parse(r.budget_month),
        Currency(r.currency),
        r.original_amount,
        r.exchange_rate,
        r.amount,
        r.voided,
        r.void_reason,
        r.allocation_status == "pendiente",
        r.source,
    )


def _expense_row(r) -> ExpenseRow:
    return ExpenseRow(
        r.id,
        r.expense_date,
        Month.parse(r.month),
        r.pocket_id,
        r.category_id,
        r.description,
        Currency(r.currency),
        r.original_amount,
        r.exchange_rate,
        r.amount,
        r.voided,
        r.void_reason,
        r.recurring_id,
    )


INCOME_COLUMNS = (
    incomes.c.id,
    incomes.c.kind,
    incomes.c.income_date,
    incomes.c.budget_month,
    incomes.c.currency,
    incomes.c.original_amount,
    incomes.c.exchange_rate,
    incomes.c.amount,
    incomes.c.voided,
    incomes.c.void_reason,
    incomes.c.allocation_status,
    incomes.c.source,
)
EXPENSE_COLUMNS = (
    expenses.c.id,
    expenses.c.expense_date,
    expenses.c.month,
    expenses.c.pocket_id,
    expenses.c.category_id,
    expenses.c.description,
    expenses.c.currency,
    expenses.c.original_amount,
    expenses.c.exchange_rate,
    expenses.c.amount,
    expenses.c.voided,
    expenses.c.void_reason,
    expenses.c.recurring_id,
)
LIVE_EXTRA = (incomes.c.kind == IncomeKind.EXTRA.value) & incomes.c.voided.is_(False)


class SqlLedgerStore(SqlBudgetStore):
    # --- Idempotencia ---

    def get_operation(self, operation_id: str) -> StoredOperation | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(
                    idempotency_keys.c.tool,
                    idempotency_keys.c.fingerprint,
                    idempotency_keys.c.response,
                ).where(idempotency_keys.c.operation_id == operation_id)
            ).first()
        return None if row is None else StoredOperation(row.tool, row.fingerprint, row.response)

    def _write(self, operation: Operation, work: Callable[[Connection], dict]) -> dict:
        """Ejecuta `work` y guarda la clave con su respuesta, todo en una transacción."""
        try:
            with self._engine.begin() as conn:
                response = work(conn)
                conn.execute(
                    insert(idempotency_keys).values(
                        operation_id=operation.operation_id,
                        tool=operation.tool,
                        fingerprint=operation.fingerprint,
                        response=response,
                    )
                )
        except IntegrityError as exc:
            if constraint_name(exc) == OPERATION_PK:
                raise OperationTaken() from None
            raise
        return response

    # --- Ingresos ---

    @staticmethod
    def _insert_income(conn: Connection, income: NewIncome) -> int:
        """La fila del ingreso (sin repartos). La usan las tools y los avisos (Hito 12)."""
        money = income.money
        return conn.execute(
            insert(incomes)
            .values(
                income_date=income.income_date,
                kind=income.kind.value,
                budget_month=str(income.budget_month),
                amount=money.amount_crc,
                currency=money.currency.value,
                original_amount=money.original_amount,
                exchange_rate=money.exchange_rate,
                allocation_status="pendiente" if income.pending else "repartido",
                source=income.source,
            )
            .returning(incomes.c.id)
        ).scalar_one()

    @staticmethod
    def _insert_expense(conn: Connection, expense: NewExpense) -> int:
        """La fila del gasto. La usan las tools y los avisos (Hito 12)."""
        money = expense.money
        return conn.execute(
            insert(expenses)
            .values(
                expense_date=expense.expense_date,
                month=str(expense.month),
                pocket_id=expense.pocket_id,
                category_id=expense.category_id,
                description=expense.description,
                currency=money.currency.value,
                original_amount=money.original_amount,
                exchange_rate=money.exchange_rate,
                amount=money.amount_crc,
                recurring_id=expense.recurring_id,
            )
            .returning(expenses.c.id)
        ).scalar_one()

    def record_income(
        self,
        income: NewIncome,
        lines: Sequence[AllocationLine],
        operation: Operation,
        respond: Callable[[int], dict],
    ) -> dict:
        def work(conn: Connection) -> dict:
            self._guard_months(conn, [income.budget_month])
            income_id = self._insert_income(conn, income)
            if lines:
                insert_lines(conn, income_id, lines)
                self._settle_goals(conn, income.income_date)
            return respond(income_id)

        return self._write(operation, work)

    def distribute_extra(
        self,
        income_id: int,
        lines: Sequence[AllocationLine],
        operation: Operation,
        respond: Callable[[], dict],
        on: date | None = None,
    ) -> dict:
        ref = str(MovementRef(MovementKind.INCOME, income_id))

        def work(conn: Connection) -> dict:
            month = conn.execute(
                select(incomes.c.budget_month).where(incomes.c.id == income_id)
            ).scalar()
            if month is not None:
                self._guard_months(conn, [Month.parse(month)])
            # Pasa de pendiente a repartido una sola vez: dos confirmaciones simultáneas con claves
            # distintas no reparten dos veces (la segunda ya no encuentra la fila pendiente)
            changed = conn.execute(
                update(incomes)
                .where(
                    (incomes.c.id == income_id)
                    & (incomes.c.kind == IncomeKind.EXTRA.value)
                    & (incomes.c.allocation_status == "pendiente")
                    & incomes.c.voided.is_(False)
                )
                .values(allocation_status="repartido")
            ).rowcount
            if changed == 0:
                voided = conn.execute(
                    select(incomes.c.voided).where(incomes.c.id == income_id)
                ).scalar()
                raise MovementVoided(ref) if voided else ExtraAlreadyDistributed(ref)
            insert_lines(conn, income_id, lines)
            self._settle_goals(conn, on or date.today())
            return respond()

        return self._write(operation, work)

    # --- Gastos y anulación ---

    def record_expense(
        self, expense: NewExpense, operation: Operation, respond: Callable[[int], dict]
    ) -> dict:
        def work(conn: Connection) -> dict:
            self._guard_months(conn, [expense.month])
            return respond(self._insert_expense(conn, expense))

        try:
            return self._write(operation, work)
        except IntegrityError as exc:
            if constraint_name(exc) == PAYMENT_INDEX and expense.recurring_id is not None:
                raise RecurringAlreadyPaid(
                    str(RecurringRef(expense.recurring_id)), str(expense.month)
                ) from None
            raise

    def void_movement(
        self,
        ref: MovementRef,
        reason: str,
        voided_at: datetime,
        operation: Operation,
        response: dict,
        on: date | None = None,
    ) -> None:
        table = incomes if ref.kind is MovementKind.INCOME else expenses
        month_column = incomes.c.budget_month if table is incomes else expenses.c.month

        def work(conn: Connection) -> dict:
            month = conn.execute(select(month_column).where(table.c.id == ref.number)).scalar()
            if month is not None:  # RN-53: solo se anula en un mes abierto
                self._guard_months(conn, [Month.parse(month)])
            changed = conn.execute(
                update(table)
                .where((table.c.id == ref.number) & table.c.voided.is_(False))
                .values(voided=True, voided_at=voided_at, void_reason=reason)
            ).rowcount
            if changed == 0:
                exists = conn.execute(select(table.c.id).where(table.c.id == ref.number)).first()
                raise AlreadyVoided(str(ref)) if exists else MovementNotFound(str(ref))
            if ref.kind is MovementKind.EXPENSE:  # anular un gasto sube el saldo de su bolsa
                self._settle_goals(conn, on or voided_at.date())
            return response

        self._write(operation, work)

    # --- Categorías ---

    def list_categories(self) -> list[Category]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(
                    categories.c.id, categories.c.name, categories.c.pocket_id, categories.c.active
                ).order_by(categories.c.id)
            ).all()
        return [Category(r.id, r.name, r.pocket_id, r.active) for r in rows]

    def create_category(self, name: str, pocket_id: int) -> Category:
        try:
            with self._engine.begin() as conn:
                category_id = conn.execute(
                    insert(categories)
                    .values(name=name, pocket_id=pocket_id)
                    .returning(categories.c.id)
                ).scalar_one()
        except IntegrityError as exc:
            if constraint_name(exc) == CATEGORY_NAME_INDEX:
                raise CategoryAlreadyExists(name) from None
            raise
        return Category(category_id, name, pocket_id)

    # --- Lecturas ---

    def get_income(self, income_id: int) -> IncomeRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(*INCOME_COLUMNS).where(incomes.c.id == income_id)).first()
        return None if row is None else _income_row(row)

    def get_expense(self, expense_id: int) -> ExpenseRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(*EXPENSE_COLUMNS).where(expenses.c.id == expense_id)).first()
        return None if row is None else _expense_row(row)

    def income_lines(self, income_id: int) -> list[AllocationLine]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(
                    income_allocations.c.pocket_id,
                    income_allocations.c.percentage,
                    income_allocations.c.amount,
                )
                .where(income_allocations.c.income_id == income_id)
                .order_by(income_allocations.c.pocket_id)
            ).all()
        return [AllocationLine(r.pocket_id, r.percentage, r.amount) for r in rows]

    def recent_incomes(
        self, month: Month | None, include_voided: bool, limit: int
    ) -> list[IncomeRow]:
        query = select(*INCOME_COLUMNS)
        if month is not None:
            query = query.where(incomes.c.budget_month == str(month))
        if not include_voided:
            query = query.where(incomes.c.voided.is_(False))
        query = query.order_by(incomes.c.income_date.desc(), incomes.c.id.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [_income_row(r) for r in conn.execute(query).all()]

    def recent_expenses(
        self, month: Month | None, pocket_id: int | None, include_voided: bool, limit: int
    ) -> list[ExpenseRow]:
        query = select(*EXPENSE_COLUMNS)
        if month is not None:
            query = query.where(expenses.c.month == str(month))
        if pocket_id is not None:
            query = query.where(expenses.c.pocket_id == pocket_id)
        if not include_voided:
            query = query.where(LIVE_EXPENSE)
        query = query.order_by(expenses.c.expense_date.desc(), expenses.c.id.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [_expense_row(r) for r in conn.execute(query).all()]

    def expenses_in_month(self, month: Month) -> list[ExpenseRow]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(*EXPENSE_COLUMNS).where((expenses.c.month == str(month)) & LIVE_EXPENSE)
            ).all()
        return [_expense_row(r) for r in rows]

    def base_income_total(self, month: Month) -> int:
        with self._engine.connect() as conn:
            return int(
                conn.execute(
                    select(func.coalesce(func.sum(incomes.c.amount), 0)).where(
                        (incomes.c.kind == IncomeKind.BASE.value)
                        & (incomes.c.budget_month == str(month))
                        & incomes.c.voided.is_(False)
                    )
                ).scalar_one()
            )

    def extra_income_total(self, month: Month) -> int:
        with self._engine.connect() as conn:
            return int(
                conn.execute(
                    select(func.coalesce(func.sum(incomes.c.amount), 0)).where(
                        LIVE_EXTRA
                        & (incomes.c.allocation_status == "repartido")
                        & (incomes.c.budget_month == str(month))
                    )
                ).scalar_one()
            )

    def pending_extras(self) -> list[IncomeRow]:
        query = (
            select(*INCOME_COLUMNS)
            .where(LIVE_EXTRA & (incomes.c.allocation_status == "pendiente"))
            .order_by(incomes.c.id)
        )
        with self._engine.connect() as conn:
            return [_income_row(r) for r in conn.execute(query).all()]

    def distributed_extras(self, limit: int) -> list[IncomeRow]:
        query = (
            select(*INCOME_COLUMNS)
            .where(LIVE_EXTRA & (incomes.c.allocation_status == "repartido"))
            .order_by(incomes.c.income_date.desc(), incomes.c.id.desc())
            .limit(limit)
        )
        with self._engine.connect() as conn:
            return [_income_row(r) for r in conn.execute(query).all()]

    # --- Gastos fijos (Hito 6) ---

    def list_recurring(self) -> list[RecurringTemplate]:
        with self._engine.connect() as conn:
            rows = conn.execute(select(recurring_expenses).order_by(recurring_expenses.c.id)).all()
            amounts: dict[int, list[tuple[Month, int]]] = {}
            for a in conn.execute(
                select(recurring_expense_amounts).order_by(
                    recurring_expense_amounts.c.recurring_id,
                    recurring_expense_amounts.c.from_month,
                )
            ).all():
                amounts.setdefault(a.recurring_id, []).append(
                    (Month.parse(a.from_month), a.original_amount)
                )
        return [
            RecurringTemplate(
                r.id,
                r.name,
                Currency(r.currency),
                r.day_of_month,
                r.pocket_id,
                r.category_id,
                Month.parse(r.start_month),
                r.active,
                tuple(amounts.get(r.id, ())),
            )
            for r in rows
        ]

    def _recurring_write(self, operation: Operation, work: Callable[[Connection], dict]) -> dict:
        try:
            return self._write(operation, work)
        except IntegrityError as exc:
            if constraint_name(exc) == RECURRING_NAME_INDEX:
                raise RecurringNameTaken() from None
            raise

    def create_recurring(
        self, new: NewRecurring, operation: Operation, respond: Callable[[int], dict]
    ) -> dict:
        def work(conn: Connection) -> dict:
            recurring_id = conn.execute(
                insert(recurring_expenses)
                .values(
                    name=new.name,
                    currency=new.currency.value,
                    day_of_month=new.day_of_month,
                    pocket_id=new.pocket_id,
                    category_id=new.category_id,
                    start_month=str(new.start_month),
                )
                .returning(recurring_expenses.c.id)
            ).scalar_one()
            conn.execute(
                insert(recurring_expense_amounts).values(
                    recurring_id=recurring_id,
                    from_month=str(new.start_month),
                    original_amount=new.original_amount,
                )
            )
            return respond(recurring_id)

        return self._recurring_write(operation, work)

    def update_recurring(
        self, change: RecurringChange, operation: Operation, respond: Callable[[], dict]
    ) -> dict:
        def work(conn: Connection) -> dict:
            values = {
                key: value
                for key, value in (
                    ("name", change.name),
                    ("day_of_month", change.day_of_month),
                    ("pocket_id", change.pocket_id),
                    ("category_id", change.category_id),
                )
                if value is not None
            }
            if values:
                conn.execute(
                    update(recurring_expenses)
                    .where(recurring_expenses.c.id == change.recurring_id)
                    .values(**values)
                )
            if change.amount is not None:
                since, amount = change.amount
                statement = pg_insert(recurring_expense_amounts).values(
                    recurring_id=change.recurring_id,
                    from_month=str(since),
                    original_amount=amount,
                )
                conn.execute(
                    statement.on_conflict_do_update(
                        index_elements=["recurring_id", "from_month"],
                        set_={"original_amount": statement.excluded.original_amount},
                    )
                )
            return respond()

        return self._recurring_write(operation, work)

    def deactivate_recurring(
        self,
        recurring_id: int,
        at: datetime,
        operation: Operation,
        respond: Callable[[], dict],
    ) -> dict:
        def work(conn: Connection) -> dict:
            conn.execute(
                update(recurring_expenses)
                .where((recurring_expenses.c.id == recurring_id) & recurring_expenses.c.active)
                .values(active=False, deactivated_at=at)
            )
            return respond()

        return self._write(operation, work)

    def recurring_payments(self, month: Month) -> dict[int, int]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(expenses.c.recurring_id, expenses.c.id).where(
                    expenses.c.recurring_id.is_not(None)
                    & (expenses.c.month == str(month))
                    & LIVE_EXPENSE
                )
            ).all()
        return {r.recurring_id: r.id for r in rows}

    # --- Bolsas flexibles (Hito 7) ---

    def future_allocation_months(self, after: Month) -> list[Month]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(budget_month_allocations.c.month)
                .where(budget_month_allocations.c.month > str(after))
                .distinct()
                .order_by(budget_month_allocations.c.month)
            ).scalars()
            return [Month.parse(m) for m in rows]

    @staticmethod
    def _replace_rows(conn: Connection, month: Month, rows: dict[int, int]) -> None:
        conn.execute(
            delete(budget_month_allocations).where(budget_month_allocations.c.month == str(month))
        )
        if rows:
            conn.execute(
                insert(budget_month_allocations),
                [
                    {"month": str(month), "pocket_id": pid, "percentage": pct}
                    for pid, pct in rows.items()
                ],
            )

    def create_pocket(
        self, new: NewPocket, operation: Operation, respond: Callable[[int], dict]
    ) -> dict:
        def work(conn: Connection) -> dict:
            self._guard_months(conn, [new.month])
            pocket_id = conn.execute(
                insert(pockets)
                .values(name=new.name, behavior=new.behavior.value, group_name=new.group)
                .returning(pockets.c.id)
            ).scalar_one()
            self._replace_rows(conn, new.month, {**new.existing, pocket_id: new.share})
            return respond(pocket_id)

        try:
            return self._write(operation, work)
        except IntegrityError as exc:
            if constraint_name(exc) == POCKET_NAME_INDEX:
                raise PocketAlreadyExists() from None
            raise

    def archive_pocket(
        self,
        pocket_id: int,
        at: datetime,
        months: dict[Month, dict[int, int]],
        operation: Operation,
        respond: Callable[[], dict],
        verify: Callable[[LedgerSnapshot], None] | None = None,
    ) -> dict:
        def work(conn: Connection) -> dict:
            self._guard_months(conn, months)
            snapshot = self._lock_and_read(conn, [pocket_id])
            if verify is not None:
                verify(snapshot)  # RN-18 con lo que hay ahora, con la bolsa bloqueada
            conn.execute(
                update(pockets)
                .where((pockets.c.id == pocket_id) & pockets.c.active)
                .values(active=False, archived_at=at)
            )
            # 6.5: una acumulable archivada deja de ser destino sugerido (PROPUESTO 16)
            conn.execute(
                update(pockets)
                .where(pockets.c.surplus_target_pocket_id == pocket_id)
                .values(surplus_target_pocket_id=None)
            )
            conn.execute(
                update(savings_goals)
                .where(
                    (savings_goals.c.pocket_id == pocket_id) & savings_goals.c.archived_at.is_(None)
                )
                .values(archived_at=at)
            )
            for month, rows in months.items():
                self._replace_rows(conn, month, rows)
            return respond()

        return self._write(operation, work)

    # --- Metas (Hito 7) ---

    def list_goals(self) -> list[Goal]:
        with self._engine.connect() as conn:
            return self._read_goals(conn)

    def _goal_write(self, operation: Operation, work: Callable[[Connection], dict]) -> dict:
        try:
            return self._write(operation, work)
        except IntegrityError as exc:
            if constraint_name(exc) == ACTIVE_GOAL_INDEX:
                raise GoalAlreadyActive("otra") from None
            raise

    def create_goal(
        self, new: NewGoal, operation: Operation, respond: Callable[[int], dict], on: date
    ) -> dict:
        def work(conn: Connection) -> dict:
            goal_id = conn.execute(
                insert(savings_goals)
                .values(
                    pocket_id=new.pocket_id,
                    name=new.name,
                    target_amount=new.target_amount,
                    target_date=new.target_date,
                    status=GoalStatus.ACTIVE.value,
                    created_on=new.created_on,
                )
                .returning(savings_goals.c.id)
            ).scalar_one()
            self._settle_goals(conn, on)
            return respond(goal_id)

        return self._goal_write(operation, work)

    def update_goal(
        self, change: GoalChange, operation: Operation, respond: Callable[[], dict], on: date
    ) -> dict:
        def work(conn: Connection) -> dict:
            values: dict[str, object] = {}
            if change.target_amount is not None:
                values["target_amount"] = change.target_amount
            if change.target_date is not None:
                values["target_date"] = change.target_date
            elif change.clear_target_date:
                values["target_date"] = None
            if change.status is not None:
                values["status"] = change.status.value
            if values:
                conn.execute(
                    update(savings_goals)
                    .where(savings_goals.c.id == change.goal_id)
                    .values(**values)
                )
            self._settle_goals(conn, on)
            return respond()

        return self._goal_write(operation, work)

    # --- Transferencias (Hito 8) ---

    def _lock_and_read(self, conn: Connection, pocket_ids: Sequence[int]) -> LedgerSnapshot:
        """Bloquea las bolsas en orden de id (sin interbloqueos entre dos transferencias cruzadas) y
        lee, ya dentro de la transacción, sus repartos, gastos y transferencias vigentes."""
        ids = sorted(set(pocket_ids))
        rows = conn.execute(
            select(pockets.c.id, pockets.c.name, pockets.c.behavior, pockets.c.active)
            .where(pockets.c.id.in_(ids))
            .order_by(pockets.c.id)
            .with_for_update()
        ).all()
        locked = {r.id: Pocket(r.id, r.name, Behavior(r.behavior), r.active) for r in rows}
        entries = [
            AllocationEntry(r.pocket_id, Month.parse(r.budget_month), r.amount, IncomeKind(r.kind))
            for r in conn.execute(
                select(
                    income_allocations.c.pocket_id,
                    incomes.c.budget_month,
                    income_allocations.c.amount,
                    incomes.c.kind,
                )
                .select_from(
                    income_allocations.join(incomes, incomes.c.id == income_allocations.c.income_id)
                )
                .where(LIVE_INCOME & income_allocations.c.pocket_id.in_(ids))
            ).all()
        ]
        spent = [
            ExpenseEntry(r.pocket_id, Month.parse(r.month), r.amount)
            for r in conn.execute(
                select(expenses.c.pocket_id, expenses.c.month, expenses.c.amount).where(
                    LIVE_EXPENSE & expenses.c.pocket_id.in_(ids)
                )
            ).all()
        ]
        return LedgerSnapshot(locked, entries, spent, self._read_transfers(conn, ids))

    def record_transfer(
        self,
        new: NewTransfer,
        operation: Operation,
        verify: Callable[[LedgerSnapshot], Callable[[int], dict]],
        on: date,
    ) -> dict:
        def work(conn: Connection) -> dict:
            self._guard_months(conn, [new.month])  # RN-44
            snapshot = self._lock_and_read(conn, [new.from_pocket_id, new.to_pocket_id])
            respond = verify(snapshot)  # RN-41/RN-42 otra vez, con las bolsas bloqueadas
            transfer_id = conn.execute(
                insert(transfers)
                .values(
                    transfer_date=new.transfer_date,
                    month=str(new.month),
                    from_pocket_id=new.from_pocket_id,
                    to_pocket_id=new.to_pocket_id,
                    amount=new.amount,
                    reason=new.reason.value,
                    note=new.note,
                )
                .returning(transfers.c.id)
            ).scalar_one()
            self._settle_goals(conn, on)  # el destino puede alcanzar su meta (RN-24)
            return respond(transfer_id)

        return self._write(operation, work)

    def list_transfers(
        self, month: Month | None, pocket_id: int | None, limit: int
    ) -> list[TransferRow]:
        query = select(transfers)
        if month is not None:
            query = query.where(transfers.c.month == str(month))
        if pocket_id is not None:
            query = query.where(
                (transfers.c.from_pocket_id == pocket_id) | (transfers.c.to_pocket_id == pocket_id)
            )
        query = query.order_by(transfers.c.transfer_date.desc(), transfers.c.id.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [
                TransferRow(
                    r.id,
                    r.transfer_date,
                    Month.parse(r.month),
                    r.from_pocket_id,
                    r.to_pocket_id,
                    r.amount,
                    TransferReason(r.reason),
                    r.note,
                )
                for r in conn.execute(query).all()
            ]

    # --- Cierre de mes (Hito 9) ---

    def _read_closure_snapshot(self, conn: Connection, month: Month) -> ClosureSnapshot:
        pocket_rows = conn.execute(
            select(pockets.c.id, pockets.c.name, pockets.c.behavior, pockets.c.active).order_by(
                pockets.c.id
            )
        ).all()
        entries = [
            AllocationEntry(r.pocket_id, Month.parse(r.budget_month), r.amount, IncomeKind(r.kind))
            for r in conn.execute(
                select(
                    income_allocations.c.pocket_id,
                    incomes.c.budget_month,
                    income_allocations.c.amount,
                    incomes.c.kind,
                )
                .select_from(
                    income_allocations.join(incomes, incomes.c.id == income_allocations.c.income_id)
                )
                .where(LIVE_INCOME)
            ).all()
        ]
        spent = [
            ExpenseEntry(r.pocket_id, Month.parse(r.month), r.amount)
            for r in conn.execute(
                select(expenses.c.pocket_id, expenses.c.month, expenses.c.amount).where(
                    LIVE_EXPENSE
                )
            ).all()
        ]
        pending = conn.execute(
            select(incomes.c.id)
            .where(
                LIVE_EXTRA
                & (incomes.c.allocation_status == "pendiente")
                & (incomes.c.budget_month == str(month))
            )
            .order_by(incomes.c.id)
        ).scalars()
        return ClosureSnapshot(
            month,
            [Pocket(r.id, r.name, Behavior(r.behavior), r.active) for r in pocket_rows],
            entries,
            spent,
            self._read_transfers(conn),
            self._read_goals(conn),
            ClosureState(self._read_closed(conn), self._read_movement_months(conn)),
            list(pending),
            self._read_surplus_targets(conn),
        )

    def closure_snapshot(self, month: Month) -> ClosureSnapshot:
        with self._engine.connect() as conn:
            return self._read_closure_snapshot(conn, month)

    def closure_adjustments(self, month: Month | None) -> list[ClosureAdjustmentRow]:
        query = select(closure_adjustments).order_by(
            closure_adjustments.c.month, closure_adjustments.c.pocket_id
        )
        if month is not None:
            query = query.where(closure_adjustments.c.month == str(month))
        with self._engine.connect() as conn:
            return [
                ClosureAdjustmentRow(Month.parse(r.month), r.pocket_id, r.kind, r.amount)
                for r in conn.execute(query).all()
            ]

    def record_closure(
        self,
        month: Month,
        closed_at: datetime,
        day: date,
        operation: Operation,
        verify: Callable[[ClosureSnapshot], ClosureWrite],
    ) -> dict:
        def work(conn: Connection) -> dict:
            # Exclusivo: espera a las escrituras en curso y detiene las nuevas hasta el final
            conn.execute(select(func.pg_advisory_xact_lock(CLOSURE_LOCK_NS, 0)))
            conn.execute(select(pockets.c.id).order_by(pockets.c.id).with_for_update()).all()
            plan = verify(self._read_closure_snapshot(conn, month))
            conn.execute(
                insert(month_closures).values(
                    month=str(month), status="cerrado", closed_at=closed_at
                )
            )
            transfer_ids = []
            for from_id, to_id, amount in plan.transfers:
                transfer_ids.append(
                    conn.execute(
                        insert(transfers)
                        .values(
                            transfer_date=day,
                            month=str(month),
                            from_pocket_id=from_id,
                            to_pocket_id=to_id,
                            amount=amount,
                            reason=TransferReason.MONTH_CLOSE.value,
                            note=None,
                        )
                        .returning(transfers.c.id)
                    ).scalar_one()
                )
            self._before_adjustments(conn)
            if plan.adjustments:
                conn.execute(
                    insert(closure_adjustments),
                    [
                        {"month": str(month), "pocket_id": pid, "kind": kind, "amount": amount}
                        for pid, kind, amount in plan.adjustments
                    ],
                )
            self._settle_goals(conn, day)  # un destino puede completar una meta (RN-24)
            return plan.respond(transfer_ids)

        return self._write(operation, work)

    def _before_adjustments(self, conn: Connection) -> None:
        """Punto de prueba: las pruebas de "cierre interrumpido" fallan aquí. No hace nada."""

    @staticmethod
    def _read_surplus_targets(conn: Connection) -> dict[int, int]:
        rows = conn.execute(
            select(pockets.c.id, pockets.c.surplus_target_pocket_id).where(
                pockets.c.surplus_target_pocket_id.is_not(None)
            )
        ).all()
        return {r.id: r.surplus_target_pocket_id for r in rows}

    def surplus_targets(self) -> dict[int, int]:
        with self._engine.connect() as conn:
            return self._read_surplus_targets(conn)

    def set_surplus_target(
        self,
        pocket_id: int,
        target_id: int | None,
        operation: Operation,
        respond: Callable[[], dict],
    ) -> dict:
        def work(conn: Connection) -> dict:
            conn.execute(
                update(pockets)
                .where(pockets.c.id == pocket_id)
                .values(surplus_target_pocket_id=target_id)
            )
            return respond()

        return self._write(operation, work)
