"""Registro automático de avisos bancarios (Hito 12; RN-60 a RN-74), con el almacén en memoria.

Correos sintéticos. Cubre el registro, los duplicados, cada motivo de "requiere atención", la
resolución con vista previa y los registros sin datos.
"""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta

import pytest

from puro_pockets.domain.bank_notices.decide import SalaryRule
from puro_pockets.domain.bank_notices.inbound import email_from_raw
from puro_pockets.domain.errors import DomainError
from puro_pockets.domain.ledger import MovementKind, MovementRef
from puro_pockets.domain.money import RateRange
from puro_pockets.domain.months import Month
from puro_pockets.domain.pockets import Behavior, Pocket
from puro_pockets.services.bank_notices import BankNoticeService
from puro_pockets.services.ledger import LedgerService
from tests.notice_fakes import InMemoryNoticesStore
from tests.notice_samples import bac_purchase, bac_sinpe, bn_purchase

TODAY = date(2026, 12, 9)
RECEIVED = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
SENT = datetime(2026, 12, 4, 0, 50, tzinfo=UTC)  # BN avisa con retraso
N = Pocket(1, "Necesidades", Behavior.CONSUMO)
A = Pocket(2, "Ahorro", Behavior.ACUMULABLE)
G = Pocket(3, "Gustos", Behavior.CONSUMO)


class FakeRates:
    def __init__(self, rate: int | None = 51_234) -> None:
        self.rate = rate
        self.asked: list[date] = []

    def sale_rate(self, day: date) -> int | None:
        self.asked.append(day)
        return self.rate


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def store():
    s = InMemoryNoticesStore([N, A, G])
    s.create_category("Comida", 1)
    s.create_category("Suscripciones", 3)
    return s


def build(store, rates=None) -> BankNoticeService:
    return BankNoticeService(
        store,
        today=lambda: TODAY,
        rate_range=RateRange(300, 1000),
        now=lambda: RECEIVED,
        rates=rates,
    )


@pytest.fixture
def svc(store):
    return build(store)


def op(n: int) -> str:
    return f"op-notices-{n:04d}"


def source(svc, bank="BAC", kind="card", last4="2620", pocket="Necesidades", n=1):
    return run(svc.manage_bank_sources("add", bank, kind, last4, pocket, operation_id=op(n)))


def ingest(svc, raw: bytes, received=RECEIVED):
    email = email_from_raw(raw, received)
    assert email is not None
    return run(svc.ingest(email))


def only_notice(store):
    assert len(store.notices) == 1
    return store.notices[0]


# --- US1: un aviso auténtico crea exactamente un movimiento ---


def test_compra_bac_crea_un_gasto_en_la_bolsa_de_su_tarjeta(svc, store):
    source(svc)
    result = ingest(svc, bac_purchase(SENT))
    assert (result.outcome, result.reference) == ("registrado", "N-1")
    [expense] = store.expenses
    assert (expense.amount, expense.pocket_id, expense.category_id) == (1_200, 1, None)
    assert expense.expense_date == date(2026, 12, 3)  # la del comprobante (RN-64)
    assert expense.month == Month(2026, 12) and expense.description == "TIENDA EJEMPLO SA"
    notice = only_notice(store)
    assert notice.status == "registrado" and notice.expense_id == expense.id


def test_compra_bn_usa_su_tarjeta_y_la_regla_por_comercio(svc, store):
    source(svc, "BN", "card", "2441", "Gustos")
    run(svc.manage_merchant_rules("add", "ejemplo.com", "Suscripciones", operation_id=op(2)))
    assert ingest(svc, bn_purchase(SENT)).outcome == "registrado"
    [expense] = store.expenses
    assert expense.pocket_id == 3 and expense.amount == 1_173
    assert expense.category_id == 2  # RN-65: la regla pone la categoría


def test_regla_con_bolsa_propia_y_regla_inactiva(svc, store):
    source(svc, "BN", "card", "2441", "Gustos")
    run(svc.manage_merchant_rules("add", "prueba", "Comida", "Necesidades", operation_id=op(2)))
    ingest(svc, bn_purchase(SENT))
    assert (store.expenses[0].pocket_id, store.expenses[0].category_id) == (1, 1)
    run(svc.manage_merchant_rules("deactivate", rule="R-1", operation_id=op(3)))
    ingest(svc, bn_purchase(SENT, authorization="999999", message_id="otro"))
    assert (store.expenses[1].pocket_id, store.expenses[1].category_id) == (3, None)


def test_sinpe_debitado_es_gasto_y_acreditado_es_extra_pendiente(svc, store):
    source(svc, "BAC", "iban", "3265", "Ahorro")
    assert ingest(svc, bac_sinpe("debito", SENT, reference="D1", message_id="d1")).outcome == (
        "registrado"
    )
    assert ingest(svc, bac_sinpe("credito", SENT, reference="C1", message_id="c1")).outcome == (
        "registrado"
    )
    [expense] = store.expenses
    assert expense.amount == 57_000 and expense.pocket_id == 2
    [income] = store.incomes
    assert income.pending and income.kind.value == "extra" and income.amount == 57_000
    assert income.source == "Pago de prueba"  # el concepto: solo texto (RN-68)
    assert store.lines == []  # RN-63: nunca se reparte solo
    assert income.budget_month == Month(2026, 12)


def test_no_mueve_dinero_ni_cierra(svc, store):
    source(svc)
    ingest(svc, bac_purchase(SENT))
    assert store.transfers == [] and store.closures == {} and store.adjustments == []


# --- US2: nada falso ni repetido entra ---


def test_el_mismo_correo_dos_veces_no_duplica(svc, store):
    source(svc)
    raw = bac_purchase(SENT)
    assert ingest(svc, raw).outcome == "registrado"
    assert ingest(svc, raw).outcome == "duplicado"
    assert len(store.expenses) == 1 and len(store.notices) == 1


def test_otro_mensaje_con_la_misma_llave_no_duplica(svc, store):
    source(svc)
    assert ingest(svc, bac_purchase(SENT, message_id="uno")).outcome == "registrado"
    assert ingest(svc, bac_purchase(SENT, message_id="dos")).outcome == "duplicado"
    assert len(store.expenses) == 1


def test_sinpe_misma_referencia_por_dos_caminos(svc, store):
    source(svc, "BAC", "iban", "3265", "Ahorro")
    ingest(svc, bac_sinpe("credito", SENT, message_id="a"))
    assert ingest(svc, bac_sinpe("credito", SENT, message_id="b")).outcome == "duplicado"
    assert len(store.incomes) == 1


def test_anular_y_recibir_otra_vez_no_lo_reabre(svc, store):
    source(svc)
    ledger = LedgerService(store, today=lambda: TODAY, rate_range=RateRange(300, 1000))
    raw = bac_purchase(SENT)
    ingest(svc, raw)
    run(ledger.void_transaction("G-1", "registrado por error", "op-void-0001", confirm=True))
    assert ingest(svc, raw).outcome == "duplicado"
    assert ingest(svc, bac_purchase(SENT, message_id="otro-id")).outcome == "duplicado"
    assert len(store.expenses) == 1 and store.expenses[0].voided


def test_dos_compras_distintas_el_mismo_dia_se_registran_ambas(svc, store):
    source(svc)
    ingest(svc, bac_purchase(SENT, authorization="111111", message_id="m1"))
    ingest(svc, bac_purchase(SENT, authorization="222222", message_id="m2"))
    assert len(store.expenses) == 2  # misma bolsa, monto y fecha, pero ambos son avisos


# --- US3: lo que no cuadra queda visible ---


def reason_of(store) -> str:
    notice = only_notice(store)
    assert notice.status == "requiere_atencion"
    assert not store.expenses and not store.incomes  # sin movimiento
    return notice.reason


def test_fuente_desconocida(svc, store):
    assert ingest(svc, bac_purchase(SENT)).outcome == "requiere_atencion"
    assert reason_of(store) == "fuente_desconocida"


def test_fuente_desactivada_cuenta_como_desconocida(svc, store):
    source(svc)
    run(svc.manage_bank_sources("deactivate", source="S-1", operation_id=op(9)))
    ingest(svc, bac_purchase(SENT))
    assert reason_of(store) == "fuente_desconocida"


def test_bolsa_archivada(svc, store):
    source(svc, pocket="Gustos")
    store.pockets[2] = Pocket(3, "Gustos", Behavior.CONSUMO, False)
    ingest(svc, bac_purchase(SENT))
    assert reason_of(store) == "bolsa_archivada"


def test_mes_cerrado(svc, store):
    source(svc)
    store.closures[Month(2026, 11)] = RECEIVED
    ingest(svc, bac_purchase(SENT, when="Nov 30, 2026, 21:49"))
    assert reason_of(store) == "mes_cerrado"


def test_mes_abierto_despues_de_cerrar_otro_sigue_registrando(svc, store):
    source(svc)
    store.closures[Month(2026, 11)] = RECEIVED
    assert ingest(svc, bac_purchase(SENT)).outcome == "registrado"


def test_correo_demasiado_antiguo(svc, store):
    source(svc)
    old = RECEIVED - timedelta(days=8)
    ingest(svc, bac_purchase(old))
    assert reason_of(store) == "demasiado_antiguo"


def test_el_limite_de_siete_dias_aun_se_acepta(svc, store):
    source(svc)
    assert ingest(svc, bac_purchase(RECEIVED - timedelta(days=7))).outcome == "registrado"


def test_fecha_futura_son_datos_no_validos(svc, store):
    source(svc)
    ingest(svc, bac_purchase(SENT, when="Dic 20, 2026, 10:00"))
    assert reason_of(store) == "datos_no_validos"


def test_formato_no_reconocido_se_guarda_sin_datos(svc, store):
    ingest(svc, bac_purchase(SENT, kind="Retiro"))
    notice = only_notice(store)
    assert (notice.status, notice.reason) == ("requiere_atencion", "formato_no_reconocido")
    assert notice.notice_type is None and notice.original_amount is None and notice.merchant is None
    assert ingest(svc, bac_purchase(SENT, kind="Retiro")).outcome == "duplicado"


def test_posible_duplicado_de_un_gasto_manual(svc, store):
    source(svc)
    ledger = LedgerService(store, today=lambda: TODAY, rate_range=RateRange(300, 1000))
    run(
        ledger.add_expense(1_200, "op-manual-0001", pocket="Necesidades", expense_date="2026-12-03")
    )
    ingest(svc, bac_purchase(SENT))
    assert reason_of_with_manual(store) == "posible_duplicado"


def reason_of_with_manual(store) -> str:
    notice = only_notice(store)
    assert notice.status == "requiere_atencion" and len(store.expenses) == 1  # solo el manual
    return notice.reason


def test_gasto_manual_distinto_no_bloquea(svc, store):
    source(svc)
    ledger = LedgerService(store, today=lambda: TODAY, rate_range=RateRange(300, 1000))
    run(
        ledger.add_expense(1_201, "op-manual-0002", pocket="Necesidades", expense_date="2026-12-03")
    )
    run(ledger.add_expense(1_200, "op-manual-0003", pocket="Gustos", expense_date="2026-12-03"))
    assert ingest(svc, bac_purchase(SENT)).outcome == "registrado"


def test_posible_salario_no_crea_ingreso(svc, store):
    source(svc, "BAC", "iban", "3265", "Ahorro")
    run(svc.manage_salary_rule("set", "S-1", 50_000, 60_000, 25, 10, operation_id=op(5)))
    assert ingest(svc, bac_sinpe("credito", SENT)).outcome == "posible_salario"
    notice = only_notice(store)
    assert notice.status == "posible_salario" and not store.incomes and not store.lines


def test_credito_fuera_de_la_regla_es_extra(svc, store):
    source(svc, "BAC", "iban", "3265", "Ahorro")
    run(svc.manage_salary_rule("set", "S-1", 100_000, 200_000, 1, 31, operation_id=op(5)))
    assert ingest(svc, bac_sinpe("credito", SENT)).outcome == "registrado"  # monto fuera de rango
    assert len(store.incomes) == 1


@pytest.mark.parametrize(
    ("day", "expected"),
    [(25, True), (31, True), (1, True), (5, True), (6, False), (24, False)],
)
def test_ventana_de_salario_que_cruza_el_fin_de_mes(day, expected):
    rule = SalaryRule(1, 50_000, 60_000, 25, 5)
    assert rule.matches(1, 57_000, date(2026, 12, day)) is expected


def test_el_concepto_nunca_decide_el_salario(svc, store):
    source(svc, "BAC", "iban", "3265", "Ahorro")
    ingest(svc, bac_sinpe("credito", SENT, concept="SALARIO DICIEMBRE planilla"))
    assert only_notice(store).status == "registrado"  # sin regla: es un extra normal


def test_usd_sin_tipo_de_cambio(store):
    svc = build(store)  # sin proveedor del BCCR
    source(svc)
    ingest(svc, bac_purchase(SENT, amount="USD 10.00"))
    assert reason_of(store) == "sin_tipo_de_cambio"


def test_usd_con_tipo_de_cambio_del_bccr(store):
    rates = FakeRates(51_234)
    svc = build(store, rates)
    source(svc)
    assert ingest(svc, bac_purchase(SENT, amount="USD 10.00")).outcome == "registrado"
    [expense] = store.expenses
    assert (expense.currency.value, expense.original_amount, expense.exchange_rate) == (
        "USD",
        1_000,
        51_234,
    )
    assert expense.amount == 5_123  # 1000 centavos × 512.34 (half-up)
    assert rates.asked == [date(2026, 12, 3)]  # el de la fecha del comprobante


@pytest.mark.parametrize("rate", [None, 10, 5_000_000])
def test_usd_con_tipo_de_cambio_ausente_o_fuera_de_rango(store, rate):
    svc = build(store, FakeRates(rate))
    source(svc)
    ingest(svc, bac_purchase(SENT, amount="USD 10.00"))
    assert reason_of(store) == "sin_tipo_de_cambio"


def test_el_proveedor_que_falla_deja_el_aviso_en_atencion(store):
    class Broken:
        def sale_rate(self, day):
            raise RuntimeError("sin red")

    svc = build(store, Broken())
    source(svc)
    ingest(svc, bac_purchase(SENT, amount="USD 10.00"))
    assert reason_of(store) == "sin_tipo_de_cambio"


# --- US4: configuración ---


def test_una_fuente_activa_no_puede_estar_en_dos_bolsas(svc):
    source(svc)
    with pytest.raises(DomainError, match="ya está asignada"):
        source(svc, pocket="Gustos", n=2)
    run(svc.manage_bank_sources("deactivate", source="S-1", operation_id=op(3)))
    moved = source(svc, pocket="Gustos", n=4)
    assert [s.active for s in moved.items] == [False, True]


def test_solo_los_ultimos_4_digitos(svc):
    with pytest.raises(DomainError, match="últimos 4"):
        source(svc, last4="1234567890123456")
    with pytest.raises(DomainError, match="banco"):
        source(svc, bank="BCR")
    with pytest.raises(DomainError, match="bolsa"):
        source(svc, pocket="Inexistente")


def test_reintento_de_una_fuente_con_la_misma_clave(svc, store):
    source(svc)
    again = source(svc)
    assert len(again.items) == 1 and len(store.sources) == 1


def test_regla_de_salario_exige_cuenta_iban_activa(svc):
    source(svc)  # tarjeta
    with pytest.raises(DomainError, match="cuenta IBAN"):
        run(svc.manage_salary_rule("set", "S-1", 1, 2, 1, 2, operation_id=op(8)))
    with pytest.raises(DomainError, match="máximo"):
        run(svc.manage_salary_rule("set", "S-1", 5, 2, 1, 2, operation_id=op(8)))
    got = run(svc.manage_salary_rule("get"))
    assert got.rule is None
    source(svc, "BAC", "iban", "3265", "Ahorro", n=2)
    run(svc.manage_salary_rule("set", "S-2", 1, 2, 1, 2, operation_id=op(9)))
    with pytest.raises(DomainError, match="regla de salario usa"):
        run(svc.manage_bank_sources("deactivate", source="S-2", operation_id=op(10)))
    assert run(svc.manage_salary_rule("clear", operation_id=op(11))).rule is None


# --- US5: resolver ---


def resolve(svc, ref, action, **kw):
    return run(svc.resolve_bank_notice(ref, action, **kw))


def confirm(svc, ref, action, n, **kw):
    preview = resolve(svc, ref, action, **kw)
    assert preview.saved is False and preview.preview_token
    return resolve(
        svc,
        ref,
        action,
        confirm=True,
        preview_token=preview.preview_token,
        operation_id=op(n),
        **kw,
    )


def test_registrar_un_aviso_de_fuente_desconocida_con_vista_previa(svc, store):
    ingest(svc, bac_purchase(SENT))
    preview = resolve(svc, "N-1", "registrar", pocket="Gustos")
    assert preview.saved is False and "Gustos" in preview.summary and store.expenses == []
    done = confirm(svc, "N-1", "registrar", 20, pocket="Gustos", category="Comida")
    assert done.saved and done.movement == "G-1"
    assert (store.expenses[0].pocket_id, store.expenses[0].category_id) == (3, 1)
    assert store.notices[0].status == "registrado"
    with pytest.raises(DomainError, match="ya está resuelto"):
        resolve(svc, "N-1", "descartar", reason="otra vez")


def test_confirmar_exige_ficha_y_clave_de_operacion(svc, store):
    ingest(svc, bac_purchase(SENT))
    preview = resolve(svc, "N-1", "registrar", pocket="Gustos")
    with pytest.raises(DomainError, match="operation_id"):
        resolve(svc, "N-1", "registrar", pocket="Gustos", confirm=True, preview_token="x")
    with pytest.raises(DomainError, match="cambiaron"):
        resolve(
            svc,
            "N-1",
            "registrar",
            pocket="Gustos",
            confirm=True,
            preview_token="mala",
            operation_id=op(21),
        )
    with pytest.raises(DomainError, match="cambiaron"):  # otra bolsa: otra ficha
        resolve(
            svc,
            "N-1",
            "registrar",
            pocket="Necesidades",
            confirm=True,
            preview_token=preview.preview_token,
            operation_id=op(22),
        )
    assert store.expenses == []


def test_reintentar_la_confirmacion_no_duplica(svc, store):
    ingest(svc, bac_purchase(SENT))
    preview = resolve(svc, "N-1", "registrar", pocket="Gustos")
    args = dict(confirm=True, preview_token=preview.preview_token, operation_id=op(23))
    first = resolve(svc, "N-1", "registrar", pocket="Gustos", **args)
    again = resolve(svc, "N-1", "registrar", pocket="Gustos", **args)
    assert first.movement == again.movement and len(store.expenses) == 1


def test_registrar_un_mes_cerrado_corrigiendo_la_fecha(svc, store):
    source(svc)
    store.closures[Month(2026, 11)] = RECEIVED
    ingest(svc, bac_purchase(SENT, when="Nov 30, 2026, 21:49"))
    with pytest.raises(DomainError, match="cerrado"):
        resolve(svc, "N-1", "registrar")
    done = confirm(svc, "N-1", "registrar", 24, notice_date="2026-12-01")
    assert done.saved and store.expenses[0].expense_date == date(2026, 12, 1)


def test_registrar_usd_sin_tipo_de_cambio_exige_el_del_propietario(svc, store):
    source(svc)
    ingest(svc, bac_purchase(SENT, amount="USD 10.00"))
    with pytest.raises(DomainError, match="tipo de cambio"):
        resolve(svc, "N-1", "registrar")
    done = confirm(svc, "N-1", "registrar", 25, exchange_rate="505.00")
    assert done.saved and store.expenses[0].amount == 5_050


def test_registrar_un_credito_crea_un_extra_pendiente_sin_bolsa(svc, store):
    source(svc, "BAC", "iban", "3265", "Ahorro")
    run(svc.manage_salary_rule("set", "S-1", 50_000, 60_000, 1, 31, operation_id=op(5)))
    ingest(svc, bac_sinpe("credito", SENT))
    with pytest.raises(DomainError, match="no lleva bolsa"):
        resolve(svc, "N-1", "registrar", pocket="Ahorro")
    done = confirm(svc, "N-1", "registrar", 26)
    assert done.movement == "I-1" and store.incomes[0].pending and store.lines == []


def test_vincular_un_posible_salario_al_ingreso_base(svc, store):
    source(svc, "BAC", "iban", "3265", "Ahorro")
    run(svc.manage_salary_rule("set", "S-1", 50_000, 60_000, 1, 31, operation_id=op(5)))
    ingest(svc, bac_sinpe("credito", SENT))
    store.record_distributed_income(
        __import__("puro_pockets.domain.balances", fromlist=["IncomeKind"]).IncomeKind.BASE,
        date(2026, 12, 8),
        Month(2026, 12),
        [],
    )
    with pytest.raises(DomainError, match="ingreso base vigente"):
        resolve(svc, "N-1", "vincular", income_reference="I-99")
    done = confirm(svc, "N-1", "vincular", 27, income_reference="I-1")
    assert done.movement == "I-1" and len(store.incomes) == 1  # no crea otro ingreso
    assert store.notices[0].status == "registrado"


def test_vincular_solo_un_posible_salario(svc, store):
    ingest(svc, bac_purchase(SENT))
    with pytest.raises(DomainError, match="no es un posible salario"):
        resolve(svc, "N-1", "vincular", income_reference="I-1")


def test_descartar_exige_motivo_y_no_crea_nada(svc, store):
    ingest(svc, bac_purchase(SENT))
    with pytest.raises(DomainError, match="motivo"):
        resolve(svc, "N-1", "descartar")
    done = confirm(svc, "N-1", "descartar", 28, reason="ya lo registré a mano")
    assert done.saved and done.movement is None and not store.expenses
    assert store.notices[0].status == "descartado"
    assert ingest(svc, bac_purchase(SENT)).outcome == "duplicado"  # sigue ocupada la llave


def test_formato_no_reconocido_solo_se_descarta(svc, store):
    ingest(svc, bac_purchase(SENT, kind="Retiro"))
    with pytest.raises(DomainError, match="formato no reconocido"):
        resolve(svc, "N-1", "registrar", pocket="Gustos")
    assert confirm(svc, "N-1", "descartar", 29, reason="lo anoté a mano").saved


def test_aviso_inexistente_y_acciones_invalidas(svc):
    with pytest.raises(DomainError, match="No existe el aviso"):
        resolve(svc, "N-9", "descartar", reason="xxx")
    with pytest.raises(DomainError, match="referencia"):
        resolve(svc, "G-1", "descartar", reason="xxx")
    with pytest.raises(DomainError, match="acción"):
        resolve(svc, "N-1", "borrar")


def test_listado_y_resumen_pendiente(svc, store):
    source(svc, "BAC", "iban", "3265", "Ahorro")
    ingest(svc, bac_purchase(SENT))  # fuente desconocida
    ingest(svc, bac_sinpe("credito", SENT))  # extra registrado
    default = run(svc.list_bank_notices())
    assert [i.reference for i in default.items] == ["N-1"] and default.open_count == 1
    assert default.items[0].reason == "fuente_desconocida" and default.items[0].reason_text
    everything = run(svc.list_bank_notices("todos"))
    assert [i.reference for i in everything.items] == ["N-2", "N-1"]
    assert everything.items[0].movement == "I-1"
    assert everything.items[0].source == "BAC iban ****3265"
    pending = svc.pending_summary()
    assert (pending.attention, pending.possible_salary) == (1, 0)
    assert [i.reference for i in pending.items] == ["N-1"]
    with pytest.raises(DomainError, match="límite"):
        run(svc.list_bank_notices(limit=0))
    with pytest.raises(DomainError, match="estado"):
        run(svc.list_bank_notices("raro"))


def test_get_summary_incluye_los_avisos_pendientes(svc, store):
    ledger = LedgerService(store, today=lambda: TODAY, rate_range=RateRange(300, 1000))
    assert run(ledger.get_summary()).pending_notices is None
    ledger.pending_notices = svc.pending_summary
    ingest(svc, bac_purchase(SENT))
    summary = run(ledger.get_summary())
    assert summary.pending_notices.attention == 1


# --- RN-73: los registros no llevan datos ---


def test_los_registros_no_incluyen_montos_comercios_conceptos_ni_cuentas(svc, store, caplog):
    caplog.set_level(logging.DEBUG)
    source(svc)
    source(svc, "BAC", "iban", "3265", "Ahorro", n=2)
    ingest(svc, bac_purchase(SENT))
    ingest(svc, bac_purchase(SENT))
    ingest(svc, bac_sinpe("credito", SENT, concept="Concepto secreto 777"))
    ingest(svc, bac_purchase(SENT, kind="Retiro", message_id="x"))
    run(svc.manage_salary_rule("set", "S-2", 50_000, 60_000, 1, 31, operation_id=op(7)))
    resolve(svc, "N-3", "descartar", reason="mi motivo privado")
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ("TIENDA EJEMPLO", "1200", "57000", "57,000", "secreto", "3265", "2620", "2441"):
        assert secret not in text
    assert "Aviso N-1" in text


def test_la_huella_del_correo_no_guarda_el_correo(svc, store):
    source(svc)
    ingest(svc, bac_purchase(SENT))
    notice = store.notices[0]
    stored = repr(notice) + repr(store._hashes)
    assert "TITULAR" not in stored and "tracker" not in stored  # ni titular ni enlaces (RN-73)


def test_el_servicio_no_expone_una_forma_de_repartir_ni_mover():
    names = {n for n in dir(BankNoticeService) if not n.startswith("_")}
    assert not names & {"confirm_allocation", "transfer_between_bolsas", "close_month"}
    assert MovementRef(MovementKind.EXPENSE, 1)  # (referencia del libro mayor intacta)
