"""Acceso a la base para las notificaciones (migración 0010).

- `SqlSubscriptionStore`: lo usa el dashboard para guardar y borrar la suscripción de un celular.
  El rol del dashboard tiene `default_transaction_read_only = on`: estas escrituras abren su
  transacción con `SET TRANSACTION READ WRITE`, y el rol solo tiene permiso de escritura sobre
  `push_subscriptions` (scripts/create_dashboard_role.sql).
- `SqlNotifierStore`: lo usa el servicio `notifier` para la bandeja de salida, las suscripciones y
  los datos de cada registro con los que arma el mensaje.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import Engine, text

from puro_pockets.domain.money import Currency
from puro_pockets.domain.notifications import (
    Amount,
    MovementFacts,
    NoticeFacts,
    Subscription,
)

# --- Dashboard ---


class SubscriptionStore(Protocol):
    def count(self) -> int: ...
    def exists(self, key: str) -> bool: ...
    def save(self, subscription: Subscription) -> None: ...
    def delete(self, key: str) -> bool: ...


class SqlSubscriptionStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def count(self) -> int:
        with self._engine.connect() as conn:
            return int(conn.execute(text("SELECT count(*) FROM push_subscriptions")).scalar_one())

    def exists(self, key: str) -> bool:
        with self._engine.connect() as conn:
            return bool(
                conn.execute(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM push_subscriptions "
                        "WHERE endpoint_sha256 = :k)"
                    ),
                    {"k": key},
                ).scalar()
            )

    def save(self, subscription: Subscription) -> None:
        """Alta o renovación (mismo celular, claves nuevas): vuelve a dar la bienvenida."""
        with self._engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ WRITE"))
            conn.execute(
                text(
                    "INSERT INTO push_subscriptions (endpoint_sha256, endpoint, p256dh, auth) "
                    "VALUES (:k, :e, :p, :a) "
                    "ON CONFLICT (endpoint_sha256) DO UPDATE SET p256dh = EXCLUDED.p256dh, "
                    "auth = EXCLUDED.auth, failures = 0, welcomed = false"
                ),
                {
                    "k": subscription.key,
                    "e": subscription.endpoint,
                    "p": subscription.p256dh,
                    "a": subscription.auth,
                },
            )

    def delete(self, key: str) -> bool:
        with self._engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ WRITE"))
            result = conn.execute(
                text("DELETE FROM push_subscriptions WHERE endpoint_sha256 = :k"), {"k": key}
            )
            return result.rowcount > 0


class MemorySubscriptionStore:
    """Para las pruebas del dashboard."""

    def __init__(self) -> None:
        self.items: dict[str, Subscription] = {}

    def count(self) -> int:
        return len(self.items)

    def exists(self, key: str) -> bool:
        return key in self.items

    def save(self, subscription: Subscription) -> None:
        self.items[subscription.key] = subscription

    def delete(self, key: str) -> bool:
        return self.items.pop(key, None) is not None


# --- Notifier ---


@dataclass(frozen=True)
class OutboxEvent:
    id: int
    kind: str
    ref_id: int | None
    dedupe_key: str | None
    attempts: int


@dataclass(frozen=True)
class StoredSubscription:
    subscription: Subscription
    welcomed: bool
    failures: int


@dataclass(frozen=True)
class ExpenseFacts:
    facts: MovementFacts
    month: str
    pocket: str
    from_notice: bool  # lo registró un aviso bancario (no es un registro manual)


def _amount(crc: int, currency: str | None, original: int | None) -> Amount:
    cur = Currency(currency or "CRC")
    return Amount(crc=crc, currency=cur, original=original if cur is Currency.USD else None)


class SqlNotifierStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    # Bandeja de salida

    def claim(self, limit: int = 20) -> list[OutboxEvent]:
        """Eventos pendientes, del más antiguo al más nuevo."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, kind, ref_id, dedupe_key, attempts FROM notification_outbox "
                    "WHERE status = 'pendiente' ORDER BY id LIMIT :n"
                ),
                {"n": limit},
            ).all()
        return [OutboxEvent(r.id, r.kind, r.ref_id, r.dedupe_key, r.attempts) for r in rows]

    def finish(self, event_id: int, status: str, attempts: int) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE notification_outbox SET status = :s, attempts = :a, "
                    "processed_at = CASE WHEN :s = 'pendiente' THEN NULL ELSE now() END "
                    "WHERE id = :id"
                ),
                {"s": status, "a": attempts, "id": event_id},
            )

    def add_closure_pending(self, month: str) -> bool:
        """Un solo aviso por mes (clave única); False si ya existía."""
        with self._engine.begin() as conn:
            result = conn.execute(
                text(
                    "INSERT INTO notification_outbox (kind, dedupe_key) "
                    "VALUES ('closure_pending', :k) ON CONFLICT (dedupe_key) DO NOTHING"
                ),
                {"k": f"cierre:{month}"},
            )
            return result.rowcount > 0

    # Suscripciones

    def subscriptions(self) -> list[StoredSubscription]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT endpoint, p256dh, auth, welcomed, failures FROM push_subscriptions "
                    "ORDER BY created_at"
                )
            ).all()
        return [
            StoredSubscription(Subscription(r.endpoint, r.p256dh, r.auth), r.welcomed, r.failures)
            for r in rows
        ]

    def mark_welcomed(self, key: str) -> None:
        self._update_subscription(
            "UPDATE push_subscriptions SET welcomed = true WHERE endpoint_sha256 = :k", key
        )

    def record_success(self, key: str) -> None:
        self._update_subscription(
            "UPDATE push_subscriptions SET failures = 0, last_success_at = now() "
            "WHERE endpoint_sha256 = :k",
            key,
        )

    def record_failure(self, key: str) -> int:
        with self._engine.begin() as conn:
            value = conn.execute(
                text(
                    "UPDATE push_subscriptions SET failures = failures + 1 "
                    "WHERE endpoint_sha256 = :k RETURNING failures"
                ),
                {"k": key},
            ).scalar()
        return int(value or 0)

    def remove(self, key: str) -> None:
        self._update_subscription("DELETE FROM push_subscriptions WHERE endpoint_sha256 = :k", key)

    def _update_subscription(self, sql: str, key: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(text(sql), {"k": key})

    # Datos de cada registro (None si no existe o está anulado)

    def expense(self, expense_id: int) -> ExpenseFacts | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT e.id, e.amount, e.currency, e.original_amount, e.description, e.month, "
                    "e.voided, p.name AS pocket, c.name AS category, n.bank AS bank, "
                    "n.merchant AS merchant "
                    "FROM expenses e JOIN pockets p ON p.id = e.pocket_id "
                    "LEFT JOIN categories c ON c.id = e.category_id "
                    "LEFT JOIN bank_notices n ON n.expense_id = e.id "
                    "WHERE e.id = :id"
                ),
                {"id": expense_id},
            ).first()
        if row is None or row.voided:
            return None
        facts = MovementFacts(
            kind="expense",
            reference=f"G-{row.id}",
            amount=_amount(row.amount, row.currency, row.original_amount),
            pocket=row.pocket,
            category=row.category,
            detail=row.merchant or row.description or row.category,
            bank=row.bank,
        )
        return ExpenseFacts(facts, row.month.strip(), row.pocket, row.bank is not None)

    def income(self, income_id: int) -> tuple[MovementFacts, bool] | None:
        """(datos, vino de un aviso bancario)."""
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT i.id, i.amount, i.currency, i.original_amount, i.kind, i.source, "
                    "i.voided, n.bank AS bank "
                    "FROM incomes i LEFT JOIN bank_notices n ON n.income_id = i.id "
                    "WHERE i.id = :id"
                ),
                {"id": income_id},
            ).first()
        if row is None or row.voided:
            return None
        facts = MovementFacts(
            kind="income",
            reference=f"I-{row.id}",
            amount=_amount(row.amount, row.currency, row.original_amount),
            detail=row.source,
            extra=row.kind == "extra",
            bank=row.bank,
        )
        return facts, row.bank is not None

    def transfer(self, transfer_id: int) -> MovementFacts | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT t.id, t.amount, f.name AS origin, d.name AS target FROM transfers t "
                    "JOIN pockets f ON f.id = t.from_pocket_id "
                    "JOIN pockets d ON d.id = t.to_pocket_id WHERE t.id = :id"
                ),
                {"id": transfer_id},
            ).first()
        if row is None:
            return None
        return MovementFacts(
            kind="transfer",
            reference=f"T-{row.id}",
            amount=Amount(crc=row.amount),
            pocket=row.origin,
            target_pocket=row.target,
        )

    def notice(self, notice_id: int) -> NoticeFacts | None:
        """Solo avisos que esperan al propietario; los registrados se anuncian por su movimiento."""
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, bank, status, attention_reason, currency, original_amount, "
                    "merchant, description FROM bank_notices WHERE id = :id"
                ),
                {"id": notice_id},
            ).first()
        if row is None or row.status not in ("requiere_atencion", "posible_salario"):
            return None
        amount = None
        if row.original_amount is not None and row.currency == "CRC":
            amount = Amount(crc=row.original_amount)
        return NoticeFacts(
            reference=f"N-{row.id}",
            bank=row.bank,
            status=row.status,
            reason=row.attention_reason,
            amount=amount,
            merchant=row.merchant or row.description,
        )
