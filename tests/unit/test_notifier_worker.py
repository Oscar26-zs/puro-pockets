"""Procesador de la bandeja de salida (`Notifier`) con almacén y emisor falsos.

Comprueba qué se anuncia y qué no, la bienvenida, los reintentos, el borrado de suscripciones
vencidas y que los registros no llevan montos, comercios ni direcciones.
"""

import logging

import pytest

from puro_pockets.db.push_store import ExpenseFacts, OutboxEvent, StoredSubscription
from puro_pockets.domain.notifications import Amount, MovementFacts, NoticeFacts, Subscription
from puro_pockets.notifier.webpush import PushResult
from puro_pockets.notifier.worker import MAX_REJECTIONS, Notifier

P256 = "B" + "A" * 86
AUTH = "A" * 22


def sub(n: int) -> Subscription:
    return Subscription(f"https://fcm.googleapis.com/fcm/send/{n}", P256, AUTH)


class FakeStore:
    def __init__(self):
        self.events: list[OutboxEvent] = []
        self.finished: dict[int, tuple[str, int]] = {}
        self.subs: dict[str, StoredSubscription] = {}
        self.failures: dict[str, int] = {}
        self.closures: set[str] = set()
        self.expenses: dict[int, ExpenseFacts] = {}
        self.incomes: dict[int, tuple[MovementFacts, bool]] = {}
        self.transfers: dict[int, MovementFacts] = {}
        self.notices: dict[int, NoticeFacts] = {}

    def add_sub(self, n: int, welcomed=True):
        s = sub(n)
        self.subs[s.key] = StoredSubscription(s, welcomed, 0)
        return s

    def claim(self, limit=20):
        return [e for e in self.events if e.id not in self.finished][:limit]

    def finish(self, event_id, status, attempts):
        if status == "pendiente":
            self.events = [
                OutboxEvent(e.id, e.kind, e.ref_id, e.dedupe_key, attempts)
                if e.id == event_id
                else e
                for e in self.events
            ]
            return
        self.finished[event_id] = (status, attempts)

    def add_closure_pending(self, month):
        if month in self.closures:
            return False
        self.closures.add(month)
        self.events.append(
            OutboxEvent(100 + len(self.closures), "closure_pending", None, f"cierre:{month}", 0)
        )
        return True

    def subscriptions(self):
        return list(self.subs.values())

    def mark_welcomed(self, key):
        s = self.subs[key]
        self.subs[key] = StoredSubscription(s.subscription, True, s.failures)

    def record_success(self, key):
        self.failures[key] = 0

    def record_failure(self, key):
        self.failures[key] = self.failures.get(key, 0) + 1
        return self.failures[key]

    def remove(self, key):
        self.subs.pop(key, None)

    def expense(self, i):
        return self.expenses.get(i)

    def income(self, i):
        return self.incomes.get(i)

    def transfer(self, i):
        return self.transfers.get(i)

    def notice(self, i):
        return self.notices.get(i)


class FakeSender:
    def __init__(self, result=PushResult.SENT):
        self.result = result
        self.sent: list[tuple[str, object]] = []

    def send(self, subscription, message):
        self.sent.append((subscription.endpoint, message))
        return self.result(subscription) if callable(self.result) else self.result


def expense(i, *, bank="BAC", pocket="Necesidades"):
    facts = MovementFacts(
        kind="expense",
        reference=f"G-{i}",
        amount=Amount(12_500),
        pocket=pocket,
        detail="AUTO MERCADO",
        bank=bank,
    )
    return ExpenseFacts(facts, "2026-12", pocket, bank is not None)


def make(store, sender=None, *, overspent=None, closures=(), **kw):
    sender = sender or FakeSender()
    notifier = Notifier(
        store,
        sender,
        overspent=overspent or (lambda m, p: None),
        pending_closures=lambda: list(closures),
        **kw,
    )
    return notifier, sender


def event(i, kind, ref=None, attempts=0):
    return OutboxEvent(i, kind, ref if ref is not None else i, None, attempts)


# --- Qué se anuncia ---


def test_gasto_de_aviso_bancario_se_anuncia():
    store = FakeStore()
    store.add_sub(1)
    store.expenses[7] = expense(7)
    store.events = [event(1, "expense", 7)]
    notifier, sender = make(store)
    assert notifier.run_once() == 1
    assert store.finished[1] == ("enviado", 1)
    assert [m.title for _, m in sender.sent] == ["Gasto registrado (BAC)"]


def test_gasto_manual_no_se_anuncia_por_defecto_pero_si_con_la_opcion():
    store = FakeStore()
    store.add_sub(1)
    store.expenses[7] = expense(7, bank=None)
    store.events = [event(1, "expense", 7)]
    notifier, sender = make(store)
    notifier.run_once()
    assert store.finished[1] == ("omitido", 1) and sender.sent == []

    store2 = FakeStore()
    store2.add_sub(1)
    store2.expenses[7] = expense(7, bank=None)
    store2.events = [event(1, "expense", 7)]
    notifier2, sender2 = make(store2, manual_movements=True)
    notifier2.run_once()
    assert [m.title for _, m in sender2.sent] == ["Gasto registrado"]


def test_bolsa_en_negativo_se_anuncia_aunque_el_gasto_sea_manual():
    store = FakeStore()
    store.add_sub(1)
    store.expenses[7] = expense(7, bank=None, pocket="Gustos")
    store.events = [event(1, "expense", 7)]
    asked = []

    def overspent(month, pocket):
        asked.append((month, pocket))
        return -3_200

    notifier, sender = make(store, overspent=overspent)
    notifier.run_once()
    assert asked == [("2026-12", "Gustos")]
    assert [m.title for _, m in sender.sent] == ["Bolsa en negativo"]
    assert store.finished[1][0] == "enviado"


def test_ingreso_de_aviso_y_transferencia_manual():
    store = FakeStore()
    store.add_sub(1)
    store.incomes[3] = (
        MovementFacts(kind="income", reference="I-3", amount=Amount(50_000), extra=True, bank="BN"),
        True,
    )
    store.transfers[4] = MovementFacts(
        kind="transfer", reference="T-4", amount=Amount(1_000), pocket="A", target_pocket="B"
    )
    store.events = [event(1, "income", 3), event(2, "transfer", 4)]
    notifier, sender = make(store)
    notifier.run_once()
    assert [m.title for _, m in sender.sent] == ["Ingreso extra registrado (BN)"]
    assert store.finished[2] == ("omitido", 1)  # transferencia: solo con registros manuales


def test_aviso_por_revisar_se_anuncia_y_el_registrado_no():
    store = FakeStore()
    store.add_sub(1)
    store.notices[5] = NoticeFacts("N-5", "BAC", "requiere_atencion", "posible_duplicado")
    store.events = [event(1, "notice", 5), event(2, "notice", 6)]  # 6: registrado → None
    notifier, sender = make(store)
    notifier.run_once()
    assert [m.title for _, m in sender.sent] == ["Aviso bancario por revisar (BAC)"]
    assert store.finished[2] == ("omitido", 1)


def test_movimiento_anulado_o_inexistente_no_se_anuncia():
    store = FakeStore()
    store.add_sub(1)
    store.events = [event(1, "expense", 99)]
    notifier, sender = make(store)
    notifier.run_once()
    assert store.finished[1] == ("omitido", 1) and sender.sent == []


def test_cierre_pendiente_una_vez_por_mes():
    store = FakeStore()
    store.add_sub(1)
    notifier, sender = make(store, closures=["2026-11"])
    notifier.check_closures()
    notifier.check_closures()  # no se repite
    notifier.run_once()
    assert [m.title for _, m in sender.sent] == ["Cierre de mes pendiente"]


def test_cierre_ya_hecho_cuando_toca_enviar_se_omite():
    store = FakeStore()
    store.add_sub(1)
    store.events = [OutboxEvent(1, "closure_pending", None, "cierre:2026-10", 0)]
    notifier, sender = make(store, closures=[])
    notifier.run_once()
    assert store.finished[1] == ("omitido", 1) and sender.sent == []


# --- Entrega ---


def test_sin_celulares_suscritos_se_omite():
    store = FakeStore()
    store.expenses[7] = expense(7)
    store.events = [event(1, "expense", 7)]
    notifier, sender = make(store)
    notifier.run_once()
    assert store.finished[1] == ("omitido", 1) and sender.sent == []


def test_cada_celular_recibe_el_mensaje():
    store = FakeStore()
    store.add_sub(1)
    store.add_sub(2)
    store.expenses[7] = expense(7)
    store.events = [event(1, "expense", 7)]
    notifier, sender = make(store)
    notifier.run_once()
    assert sorted(url for url, _ in sender.sent) == [sub(1).endpoint, sub(2).endpoint]


def test_bienvenida_a_un_celular_nuevo_una_sola_vez():
    store = FakeStore()
    store.add_sub(1, welcomed=False)
    notifier, sender = make(store)
    notifier.run_once()
    notifier.run_once()
    assert [m.title for _, m in sender.sent] == ["Notificaciones activadas"]


def test_suscripcion_vencida_se_borra():
    store = FakeStore()
    store.add_sub(1)
    store.expenses[7] = expense(7)
    store.events = [event(1, "expense", 7)]
    notifier, _ = make(store, FakeSender(PushResult.GONE))
    notifier.run_once()
    assert store.subs == {}
    assert store.finished[1] == ("fallido", 1)


def test_suscripcion_rechazada_varias_veces_se_borra():
    store = FakeStore()
    store.add_sub(1, welcomed=False)
    notifier, _ = make(store, FakeSender(PushResult.REJECTED))
    for _ in range(MAX_REJECTIONS):
        notifier.run_once()
    assert store.subs == {}


def test_problema_temporal_se_reintenta_hasta_el_maximo():
    store = FakeStore()
    store.add_sub(1)
    store.expenses[7] = expense(7)
    store.events = [event(1, "expense", 7)]
    notifier, sender = make(store, FakeSender(PushResult.RETRY), max_attempts=3)
    notifier.run_once()
    notifier.run_once()
    assert 1 not in store.finished  # sigue pendiente
    notifier.run_once()
    assert store.finished[1] == ("fallido", 3)
    assert len(sender.sent) == 3


def test_si_un_celular_lo_recibe_no_se_reintenta():
    store = FakeStore()
    store.add_sub(1)
    store.add_sub(2)
    store.expenses[7] = expense(7)
    store.events = [event(1, "expense", 7)]
    ok = sub(1).endpoint
    sender = FakeSender(lambda s: PushResult.SENT if s.endpoint == ok else PushResult.RETRY)
    notifier, _ = make(store, sender)
    notifier.run_once()
    assert store.finished[1] == ("enviado", 1)


def test_un_evento_roto_no_detiene_a_los_demas():
    store = FakeStore()
    store.add_sub(1)
    store.expenses[8] = expense(8)
    store.events = [event(1, "expense", 7), event(2, "expense", 8)]
    original = store.expense

    def broken(i):
        if i == 7:
            raise RuntimeError("base")
        return original(i)

    store.expense = broken
    notifier, sender = make(store, max_attempts=2)
    notifier.run_once()
    assert 1 not in store.finished and store.finished[2][0] == "enviado"
    notifier.run_once()
    assert store.finished[1] == ("fallido", 2)


@pytest.mark.parametrize("show_amounts", [False, True])
def test_los_registros_no_llevan_montos_comercios_ni_direcciones(caplog, show_amounts):
    store = FakeStore()
    store.add_sub(1, welcomed=False)
    store.expenses[7] = expense(7)
    store.events = [event(1, "expense", 7)]
    notifier, _ = make(store, overspent=lambda m, p: -3_200, show_amounts=show_amounts)
    with caplog.at_level(logging.INFO, logger="puro_pockets.notifier"):
        notifier.run_once()
    text = caplog.text
    assert text  # sí registra
    for secret in ("12 500", "12500", "3 200", "AUTO MERCADO", "fcm.googleapis.com", "Necesidades"):
        assert secret not in text
