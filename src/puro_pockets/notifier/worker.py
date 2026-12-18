"""Procesamiento de la bandeja de salida: un evento → mensajes → envío a cada celular suscrito.

Qué se anuncia (decisiones [PROPUESTO], ver specs/013-notificaciones/spec.md):

- Gasto o ingreso registrado **por un aviso bancario**: siempre.
- Aviso bancario que espera al propietario (requiere atención o posible salario): siempre.
- Bolsa que quedó en negativo tras un gasto (de cualquier origen): siempre.
- Cierre de mes pendiente: una vez por mes.
- Gasto, ingreso o transferencia registrado **por Claude**: solo con `NOTIFY_MANUAL_MOVEMENTS=true`.
- Un aviso bancario ya registrado no se anuncia dos veces: lo anuncia su gasto o ingreso.

Entrega: un evento sin celulares suscritos se marca `omitido` (no se acumulan). Si todos los envíos
fallan por un problema temporal, el evento sigue pendiente hasta `max_attempts`. Una suscripción
que el servicio de push declara vencida (404/410) se borra; una rechazada varias veces, también.
Los registros de este módulo nunca llevan montos, textos ni URLs: solo id de evento, tipo y estado.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

from puro_pockets.db.push_store import ExpenseFacts, OutboxEvent, StoredSubscription
from puro_pockets.domain.notifications import (
    WELCOME,
    Message,
    MovementFacts,
    NoticeFacts,
    closure_message,
    movement_message,
    notice_message,
    overspent_message,
)
from puro_pockets.notifier.webpush import PushResult

logger = logging.getLogger("puro_pockets.notifier")

MAX_REJECTIONS = 5


class NotifierStore(Protocol):
    def claim(self, limit: int = 20) -> list[OutboxEvent]: ...
    def finish(self, event_id: int, status: str, attempts: int) -> None: ...
    def add_closure_pending(self, month: str) -> bool: ...
    def subscriptions(self) -> list[StoredSubscription]: ...
    def mark_welcomed(self, key: str) -> None: ...
    def record_success(self, key: str) -> None: ...
    def record_failure(self, key: str) -> int: ...
    def remove(self, key: str) -> None: ...
    def expense(self, expense_id: int) -> ExpenseFacts | None: ...
    def income(self, income_id: int) -> tuple[MovementFacts, bool] | None: ...
    def transfer(self, transfer_id: int) -> MovementFacts | None: ...
    def notice(self, notice_id: int) -> NoticeFacts | None: ...


class Sender(Protocol):
    def send(self, subscription, message: Message) -> PushResult: ...


# (mes, bolsa) → cuánto falta si quedó en negativo (número negativo), o None
OverspentCheck = Callable[[str, str], int | None]
# Meses terminados sin cerrar, del más antiguo al más nuevo
PendingClosures = Callable[[], list[str]]


class Notifier:
    def __init__(
        self,
        store: NotifierStore,
        sender: Sender,
        *,
        overspent: OverspentCheck,
        pending_closures: PendingClosures,
        show_amounts: bool = False,
        manual_movements: bool = False,
        max_attempts: int = 10,
    ) -> None:
        self._store = store
        self._sender = sender
        self._overspent = overspent
        self._pending_closures = pending_closures
        self._show = show_amounts
        self._manual = manual_movements
        self._max_attempts = max_attempts

    # --- Ciclo ---

    def run_once(self) -> int:
        """Bienvenida a celulares nuevos y un lote de eventos. Devuelve los eventos procesados."""
        self.welcome_new()
        events = self._store.claim()
        for event in events:
            self.process(event)
        return len(events)

    def check_closures(self) -> None:
        for month in self._pending_closures():
            if self._store.add_closure_pending(month):
                logger.info("Cierre pendiente anotado para un mes")

    # --- Bienvenida ---

    def welcome_new(self) -> None:
        for stored in self._store.subscriptions():
            if stored.welcomed:
                continue
            result = self._deliver(stored, WELCOME)
            if result is PushResult.SENT:
                self._store.mark_welcomed(stored.subscription.key)

    # --- Eventos ---

    def process(self, event: OutboxEvent) -> None:
        attempts = event.attempts + 1
        try:
            messages = self.messages_for(event)
        except Exception as exc:  # noqa: BLE001 - un evento roto no detiene a los demás
            status = "fallido" if attempts >= self._max_attempts else "pendiente"
            logger.warning(
                "Evento %s (%s): error al armar el mensaje (%s) → %s",
                event.id,
                event.kind,
                type(exc).__name__,
                status,
            )
            self._store.finish(event.id, status, attempts)
            return
        subscriptions = self._store.subscriptions() if messages else []
        if not messages or not subscriptions:
            self._store.finish(event.id, "omitido", attempts)
            logger.info("Evento %s (%s) → omitido", event.id, event.kind)
            return
        results = [self._deliver(s, m) for m in messages for s in subscriptions]
        if PushResult.SENT in results:
            status = "enviado"
        elif all(r is PushResult.RETRY for r in results) and attempts < self._max_attempts:
            status = "pendiente"
        else:
            status = "fallido"
        self._store.finish(event.id, status, attempts)
        logger.info("Evento %s (%s) → %s", event.id, event.kind, status)

    def messages_for(self, event: OutboxEvent) -> list[Message]:
        if event.kind == "expense" and event.ref_id is not None:
            return self._expense(event.ref_id)
        if event.kind == "income" and event.ref_id is not None:
            found = self._store.income(event.ref_id)
            if found is None:
                return []
            facts, from_notice = found
            return [movement_message(facts, self._show)] if from_notice or self._manual else []
        if event.kind == "transfer" and event.ref_id is not None:
            transfer = self._store.transfer(event.ref_id)
            return [movement_message(transfer, self._show)] if transfer and self._manual else []
        if event.kind == "notice" and event.ref_id is not None:
            notice = self._store.notice(event.ref_id)
            return [notice_message(notice, self._show)] if notice else []
        if event.kind == "closure_pending" and event.dedupe_key:
            month = event.dedupe_key.removeprefix("cierre:")
            return [closure_message(month)] if month in self._pending_closures() else []
        return []

    def _expense(self, expense_id: int) -> list[Message]:
        found = self._store.expense(expense_id)
        if found is None:
            return []
        messages = []
        if found.from_notice or self._manual:
            messages.append(movement_message(found.facts, self._show))
        missing = self._overspent(found.month, found.pocket)
        if missing is not None:
            messages.append(overspent_message(found.pocket, missing, self._show))
        return messages

    # --- Envío a un celular ---

    def _deliver(self, stored: StoredSubscription, message: Message) -> PushResult:
        key = stored.subscription.key
        result = self._sender.send(stored.subscription, message)
        if result is PushResult.SENT:
            self._store.record_success(key)
        elif result is PushResult.GONE:
            self._store.remove(key)
            logger.info("Suscripción vencida: borrada")
        elif result is PushResult.REJECTED:
            if self._store.record_failure(key) >= MAX_REJECTIONS:
                self._store.remove(key)
                logger.warning("Suscripción rechazada %s veces: borrada", MAX_REJECTIONS)
        return result
