"""Avisos bancarios contra Postgres real, en la base temporal (Hito 12; correos sintéticos).

Prueba lo que solo la base garantiza: los índices únicos (RN-62), la transacción única del aviso y
su movimiento, la guardia de mes cerrado, los disparadores y la concurrencia sin duplicados.
"""

import threading
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, InternalError, OperationalError

from puro_pockets.db.notices_store import SqlNoticesStore
from puro_pockets.domain.balances import integrity_gap
from puro_pockets.domain.bank_notices.inbound import email_from_raw
from puro_pockets.domain.closures import is_closed
from puro_pockets.domain.money import RateRange
from puro_pockets.services.bank_notices import BankNoticeService
from puro_pockets.services.budget import BudgetService
from puro_pockets.services.ledger import LedgerService
from tests.notice_samples import bac_purchase, bac_sinpe, bn_purchase

pytestmark = [pytest.mark.integration]

TODAY = date(2026, 12, 9)
RECEIVED = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
SENT = datetime(2026, 12, 4, 0, 50, tzinfo=UTC)


def _services(engine):
    store = SqlNoticesStore(engine)
    service = BankNoticeService(
        store, today=lambda: TODAY, rate_range=RateRange(300, 1000), now=lambda: RECEIVED
    )
    ledger = LedgerService(store, today=lambda: TODAY, rate_range=RateRange(300, 1000))
    return store, service, ledger


def _ingest(service, raw):
    return service._ingest(email_from_raw(raw, RECEIVED))  # el hilo de la prueba hace de hilo


def _rows(engine, sql, how="all"):
    with (
        engine.connect() as conn
    ):  # se cierra: una conexión abierta bloquearía el TRUNCATE siguiente
        result = conn.execute(text(sql))
        return result.all() if how == "all" else result.one()


def _count(engine, sql):
    with engine.connect() as conn:
        return conn.execute(text(sql)).scalar()


def _setup_sources(service):
    service._add_source(("BAC", "card", "2620", "Necesidades"), "sql-src-0001")
    service._add_source(("BN", "card", "2441", "Gustos"), "sql-src-0002")
    service._add_source(("BAC", "iban", "3265", "Ahorro"), "sql-src-0003")


def test_registra_gasto_y_extra_con_su_aviso(budget_engine):
    store, service, _ = _services(budget_engine)
    _setup_sources(service)
    assert _ingest(service, bac_purchase(SENT)).outcome == "registrado"
    assert _ingest(service, bn_purchase(SENT)).outcome == "registrado"
    assert _ingest(service, bac_sinpe("credito", SENT)).outcome == "registrado"
    assert _count(budget_engine, "SELECT count(*) FROM expenses") == 2
    rows = _rows(
        budget_engine, "SELECT amount, pocket_id, expense_date FROM expenses ORDER BY id", "all"
    )
    assert [(r.amount, r.pocket_id) for r in rows] == [(1_200, 1), (1_173, 3)]
    assert rows[0].expense_date == date(2026, 12, 3)
    pending = _rows(budget_engine, "SELECT allocation_status, kind, amount FROM incomes", "all")
    assert [(p.allocation_status, p.kind, p.amount) for p in pending] == [
        ("pendiente", "extra", 57_000)
    ]
    assert _count(budget_engine, "SELECT count(*) FROM income_allocations") == 0  # RN-63
    assert _count(budget_engine, "SELECT count(*) FROM bank_notices WHERE status='registrado'") == 3


def test_el_mismo_aviso_dos_veces_y_misma_llave_no_duplican(budget_engine):
    _, service, _ = _services(budget_engine)
    _setup_sources(service)
    assert _ingest(service, bac_purchase(SENT)).outcome == "registrado"
    assert _ingest(service, bac_purchase(SENT)).outcome == "duplicado"
    assert _ingest(service, bac_purchase(SENT, message_id="otro")).outcome == "duplicado"
    assert _count(budget_engine, "SELECT count(*) FROM expenses") == 1
    assert _count(budget_engine, "SELECT count(*) FROM bank_notices") == 1


def test_anular_y_reenviar_no_lo_reabre(budget_engine):
    _, service, ledger = _services(budget_engine)
    _setup_sources(service)
    raw = bac_purchase(SENT)
    _ingest(service, raw)
    import asyncio

    asyncio.run(ledger.void_transaction("G-1", "registrado por error", "sql-void-0001", True))
    assert _ingest(service, raw).outcome == "duplicado"
    assert _count(budget_engine, "SELECT count(*) FROM expenses WHERE NOT voided") == 0
    assert _count(budget_engine, "SELECT count(*) FROM expenses") == 1


def test_dos_avisos_iguales_simultaneos_crean_un_solo_movimiento(budget_engine):
    _, service, _ = _services(budget_engine)
    _setup_sources(service)
    barrier = threading.Barrier(4)
    outcomes: list[str] = []
    errors: list[BaseException] = []

    def deliver(message_id: str):
        try:
            email = email_from_raw(bac_purchase(SENT, message_id=message_id), RECEIVED)
            barrier.wait(timeout=10)
            outcomes.append(service._ingest(email).outcome)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    # cuatro correos con la misma llave (RN-62) llegando a la vez, por caminos distintos
    threads = [threading.Thread(target=deliver, args=(f"carrera-{i}",)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    assert sorted(outcomes) == ["duplicado"] * 3 + ["registrado"]
    assert _count(budget_engine, "SELECT count(*) FROM expenses") == 1  # el perdedor revirtió todo
    assert _count(budget_engine, "SELECT count(*) FROM bank_notices") == 1


def test_el_mismo_correo_simultaneo_por_dos_caminos(budget_engine):
    _, service, _ = _services(budget_engine)
    _setup_sources(service)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def deliver():
        email = email_from_raw(bac_sinpe("credito", SENT, message_id="mismo"), RECEIVED)
        barrier.wait(timeout=10)
        outcomes.append(service._ingest(email).outcome)

    threads = [threading.Thread(target=deliver) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["duplicado", "registrado"]
    assert _count(budget_engine, "SELECT count(*) FROM incomes") == 1


def test_mes_cerrado_en_la_carrera_pasa_a_atencion(budget_engine):
    store, service, _ = _services(budget_engine)
    _setup_sources(service)
    with budget_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO month_closures (month, status, closed_at) "
                "VALUES ('2026-12','cerrado',now())"
            )
        )
    # el servicio aún cree que está abierto (el cierre llegó entre su lectura y su escritura)
    from puro_pockets.domain.closures import ClosedMonths, ClosureState

    store.closure_state = lambda: ClosureState(ClosedMonths(), frozenset())  # type: ignore[method-assign]
    assert _ingest(service, bac_purchase(SENT)).outcome == "requiere_atencion"
    row = _rows(budget_engine, "SELECT status, attention_reason FROM bank_notices", "one")
    assert (row.status, row.attention_reason) == ("requiere_atencion", "mes_cerrado")
    assert _count(budget_engine, "SELECT count(*) FROM expenses") == 0


def test_mes_cerrado_sin_carrera(budget_engine):
    _, service, _ = _services(budget_engine)
    _setup_sources(service)
    with budget_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO month_closures (month, status, closed_at) "
                "VALUES ('2026-11','cerrado',now())"
            )
        )
    assert _ingest(service, bac_purchase(SENT, when="Nov 30, 2026, 21:49")).reason == "mes_cerrado"
    assert _ingest(service, bac_purchase(SENT, authorization="777777", message_id="x")).outcome == (
        "registrado"
    )  # diciembre sigue abierto


def test_fuentes_unicas_y_reglas(budget_engine):
    store, service, _ = _services(budget_engine)
    _setup_sources(service)
    with pytest.raises(Exception, match="ya está asignada"):
        service._add_source(("BAC", "card", "2620", "Gustos"), "sql-src-0004")
    service._deactivate_source(1, "sql-src-0005")
    service._add_source(("BAC", "card", "2620", "Gustos"), "sql-src-0006")  # ya se puede
    assert [s.active for s in store.list_sources()][:1] == [False]
    # reintento con la misma clave: no duplica
    service._add_source(("BAC", "card", "2620", "Gustos"), "sql-src-0006")
    assert _count(budget_engine, "SELECT count(*) FROM bank_sources") == 4


def test_regla_de_salario_unica(budget_engine):
    store, service, _ = _services(budget_engine)
    _setup_sources(service)
    from puro_pockets.domain.bank_notices.decide import SalaryRule

    service._set_salary(SalaryRule(3, 50_000, 60_000, 1, 31), "sql-sal-0001")
    service._set_salary(SalaryRule(3, 10_000, 90_000, 25, 10), "sql-sal-0002")
    assert _count(budget_engine, "SELECT count(*) FROM bank_salary_rule") == 1
    assert store.get_salary_rule().min_amount == 10_000
    assert _ingest(service, bac_sinpe("credito", SENT)).outcome == "posible_salario"
    assert _count(budget_engine, "SELECT count(*) FROM incomes") == 0
    service._set_salary(None, "sql-sal-0003")
    assert store.get_salary_rule() is None


def test_resolver_un_aviso_es_atomico_y_una_sola_vez(budget_engine):
    store, service, _ = _services(budget_engine)
    service._add_source(("BAC", "card", "9999", "Gustos"), "sql-src-0010")
    assert _ingest(service, bac_purchase(SENT)).outcome == "requiere_atencion"  # tarjeta 2620
    preview = service._resolve(1, "registrar", _params(pocket="Gustos"), False, None, None)
    done = service._resolve(
        1, "registrar", _params(pocket="Gustos"), True, preview.preview_token, "sql-res-0001"
    )
    assert done.movement == "G-1"
    again = service._resolve(
        1, "registrar", _params(pocket="Gustos"), True, preview.preview_token, "sql-res-0001"
    )
    assert again.movement == "G-1"  # mismo reintento: no duplica
    assert _count(budget_engine, "SELECT count(*) FROM expenses") == 1
    from puro_pockets.domain.errors import DomainError

    with pytest.raises(DomainError, match="ya está resuelto"):
        service._resolve(1, "descartar", _params(reason="otra vez"), False, None, None)


def _params(**kw):
    base = {
        "pocket": None, "category": None, "amount": None, "date": None,
        "rate": None, "income": None, "reason": None,
    }  # fmt: skip
    return base | kw


def test_dos_resoluciones_simultaneas_del_mismo_aviso(budget_engine):
    _, service, _ = _services(budget_engine)
    service._add_source(("BAC", "card", "9999", "Gustos"), "sql-src-0011")
    _ingest(service, bac_purchase(SENT))
    preview = service._resolve(1, "registrar", _params(pocket="Gustos"), False, None, None)
    barrier = threading.Barrier(2)
    results: list[str] = []

    def resolve(n: int):
        barrier.wait(timeout=10)
        try:
            service._resolve(
                1,
                "registrar",
                _params(pocket="Gustos"),
                True,
                preview.preview_token,
                f"sql-res-{n:04d}",
            )
            results.append("ok")
        except Exception as exc:  # noqa: BLE001
            results.append(type(exc).__name__)

    threads = [threading.Thread(target=resolve, args=(n,)) for n in (2, 3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == ["NoticeNotResolvable", "ok"]
    assert _count(budget_engine, "SELECT count(*) FROM expenses") == 1


def test_disparadores_de_los_avisos(budget_engine):
    _, service, _ = _services(budget_engine)
    _ingest(service, bac_purchase(SENT))  # fuente desconocida: requiere atención
    _ingest(service, bac_purchase(SENT, authorization="888888", message_id="b"))
    delete = "DELETE FROM bank_notices WHERE id = 1"
    with pytest.raises((InternalError, OperationalError, IntegrityError, Exception)) as exc:
        with budget_engine.begin() as conn:
            conn.execute(text(delete))
    assert "no se borra" in str(exc.value)
    changes = [
        "UPDATE bank_notices SET original_amount = 5 WHERE id = 1",  # los datos no cambian
        "UPDATE bank_notices SET status = 'requiere_atencion' WHERE id = 1",  # no es resolver
        "UPDATE bank_notices SET status = 'registrado' WHERE id = 1",  # sin movimiento (CHECK)
    ]
    for sql in changes:
        with pytest.raises(Exception):  # noqa: B017
            with budget_engine.begin() as conn:
                conn.execute(text(sql))
    with budget_engine.begin() as conn:
        conn.execute(
            text("UPDATE bank_notices SET status='descartado', resolved_at=now() WHERE id=1")
        )
    with pytest.raises(Exception, match="ya resuelto"):
        with budget_engine.begin() as conn:
            conn.execute(text("UPDATE bank_notices SET status='registrado' WHERE id=1"))


def test_restricciones_de_las_tablas(budget_engine):
    bad = [
        "INSERT INTO bank_sources (bank, kind, last4, pocket_id) VALUES ('BCR','card','1234',1)",
        "INSERT INTO bank_sources (bank, kind, last4, pocket_id) VALUES ('BAC','card','abcd',1)",
        "INSERT INTO bank_sources (bank, kind, last4, pocket_id) VALUES ('BAC','cash','1234',1)",
        "INSERT INTO bank_sources (bank, kind, last4, pocket_id) VALUES ('BAC','card','1234',99)",
        "INSERT INTO bank_merchant_rules (pattern, category_id) VALUES ('a', 1)",
        "INSERT INTO bank_salary_rule (id, source_id, min_amount, max_amount, day_from, day_to) "
        "VALUES (2, 1, 1, 2, 1, 2)",
        "INSERT INTO bank_notices (bank, message_hash, raw_sha256, received_at, status) "
        "VALUES ('BAC', repeat('a',64), repeat('b',64), now(), 'requiere_atencion')",  # sin motivo
        "INSERT INTO bank_notices (bank, message_hash, raw_sha256, received_at, status) "
        "VALUES ('BAC', repeat('a',64), repeat('b',64), now(), 'registrado')",  # sin movimiento
        "INSERT INTO bank_notices (bank, message_hash, raw_sha256, received_at, status, "
        "attention_reason) VALUES ('XX', repeat('a',64), repeat('b',64), now(), "
        "'requiere_atencion', 'mes_cerrado')",
    ]
    for sql in bad:
        with pytest.raises(IntegrityError):
            with budget_engine.begin() as conn:
                conn.execute(text(sql))


def test_el_invariante_sigue_cuadrando_con_avisos(budget_engine):
    store, service, ledger = _services(budget_engine)
    import asyncio

    budget = BudgetService(store, today=lambda: TODAY)
    asyncio.run(
        budget.set_allocation([("Necesidades", 50), ("Ahorro", 30), ("Gustos", 20)], "2026-12")
    )
    asyncio.run(
        ledger.add_income(
            1_000_000,
            income_date="2026-12-01",
            budget_month="2026-12",
            confirm=True,
            operation_id="sql-inv-0001",
        )
    )
    _setup_sources(service)
    _ingest(service, bac_purchase(SENT))
    _ingest(service, bn_purchase(SENT))
    _ingest(service, bac_sinpe("credito", SENT))  # extra pendiente: no suma a ninguna bolsa
    _ingest(service, bac_sinpe("debito", SENT, reference="D9", message_id="d9"))
    closed = store.closure_state().closed
    gap = integrity_gap(
        store.distributed_income_total(),
        store.expense_total(),
        store.list_pockets(),
        store.allocation_entries(),
        store.expense_entries(),
        store.transfer_entries(),
        lambda m: is_closed(m, closed),
        sum(a.amount for a in store.closure_adjustments(None)),
    )
    assert gap == 0
    assert store.expense_total() == 1_200 + 1_173 + 57_000
