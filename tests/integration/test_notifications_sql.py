"""Notificaciones al celular contra Postgres real (migración 0010; datos sintéticos).

Base temporal propia y roles únicos creados con los scripts reales (solo cambia el nombre):

- Los disparadores anotan cada registro en la bandeja EN LA MISMA transacción (si se revierte, el
  evento también), también cuando registra el rol limitado de avisos bancarios.
- El rol del dashboard sigue siendo de solo lectura salvo `push_subscriptions`, y guarda la
  suscripción aunque sus transacciones sean de solo lectura por defecto.
- El rol del notifier pasa su comprobación, y la comprobación detecta permisos de más o de menos.
- De punta a punta: gasto + aviso → bandeja → `Notifier` (emisor falso) → mensajes y estados.
"""

import secrets
from datetime import date

import anyio
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from puro_pockets.api.readonly import can_write_subscriptions
from puro_pockets.api.readonly import role_problems as dashboard_problems
from puro_pockets.db.ledger_store import SqlLedgerStore
from puro_pockets.db.push_store import SqlNotifierStore, SqlSubscriptionStore
from puro_pockets.domain.money import RateRange
from puro_pockets.domain.notifications import Subscription, b64url_encode
from puro_pockets.notices.role import role_problems as notices_problems
from puro_pockets.notifier.__main__ import build_notifier
from puro_pockets.notifier.config import load_notifier_settings
from puro_pockets.notifier.role import role_problems as notifier_problems
from puro_pockets.notifier.webpush import PushResult, generate_vapid_keys
from puro_pockets.services.ledger import LedgerService
from tests.integration.conftest import REPO_ROOT, reset_budget, temporary_database

pytestmark = pytest.mark.integration

TODAY = date(2026, 12, 18)
SCRIPTS = {
    "dashboard": ("create_dashboard_role.sql", "puro_dashboard"),
    "notifier": ("create_notifier_role.sql", "puro_notifier"),
    "notices": ("create_notices_role.sql", "pp_notices"),
}
NOTICE_SQL = (
    "INSERT INTO bank_notices (bank, message_hash, raw_sha256, received_at, status, "
    "attention_reason) VALUES ('BN', :h, repeat('b',64), now(), 'requiere_atencion', "
    "'fuente_desconocida')"
)


def _sub(n: int) -> Subscription:
    return Subscription(
        f"https://fcm.googleapis.com/fcm/send/integracion-{n}",
        b64url_encode(b"\x04" + bytes([n]) * 64),
        b64url_encode(bytes([n]) * 16),
    )


@pytest.fixture(scope="module")
def world():
    suffix = secrets.token_hex(4)
    roles = {key: f"pp_test_{key}_{suffix}" for key in SCRIPTS}
    password = secrets.token_urlsafe(24)
    with temporary_database(migrate=True) as (url, name):
        owner = create_engine(url)
        reset_budget(owner, name)
        raw = owner.raw_connection()
        try:
            with raw.cursor() as cur:
                for key, (script, original) in SCRIPTS.items():
                    sql = (REPO_ROOT / "scripts" / script).read_text(encoding="utf-8")
                    cur.execute(sql.replace(original, roles[key]))
                    cur.execute(f"ALTER ROLE \"{roles[key]}\" PASSWORD '{password}'")
            raw.commit()
        finally:
            raw.close()
        engines = {
            key: create_engine(
                make_url(url).set(username=role, password=password),
                **(
                    {"connect_args": {"options": "-c default_transaction_read_only=on"}}
                    if key == "dashboard"
                    else {}
                ),
            )
            for key, role in roles.items()
        }
        try:
            yield {"owner": owner, "roles": roles, **engines}
        finally:
            for engine in engines.values():
                engine.dispose()
            owner.dispose()
    admin = create_engine(make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            for role in roles.values():
                conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
    finally:
        admin.dispose()


@pytest.fixture
def clean(world):
    with world["owner"].begin() as conn:
        conn.execute(text("TRUNCATE notification_outbox, push_subscriptions RESTART IDENTITY"))
    return world


def _outbox(engine):
    with engine.connect() as conn:
        return [
            tuple(r)
            for r in conn.execute(
                text("SELECT kind, ref_id, status FROM notification_outbox ORDER BY id")
            ).all()
        ]


def _ledger(engine) -> LedgerService:
    return LedgerService(
        SqlLedgerStore(engine), today=lambda: TODAY, rate_range=RateRange(300, 1000)
    )


# --- Disparadores ---


def test_cada_registro_deja_un_evento(clean):
    owner = clean["owner"]
    result = anyio.run(
        lambda: _ledger(owner).add_expense(
            5_000, f"op-notif-{secrets.token_hex(4)}", pocket="Gustos", expense_date="2026-12-10"
        )
    )
    expense_id = int(result.reference.split("-")[1])
    assert _outbox(owner) == [("expense", expense_id, "pendiente")]


def test_si_el_registro_se_revierte_el_evento_tambien(clean):
    owner = clean["owner"]
    with owner.connect() as conn:
        tx = conn.begin()
        conn.execute(text(NOTICE_SQL), {"h": secrets.token_hex(32)})
        tx.rollback()
    assert _outbox(owner) == []
    with owner.begin() as conn:
        conn.execute(text(NOTICE_SQL), {"h": secrets.token_hex(32)})
    assert [kind for kind, _, _ in _outbox(owner)] == ["notice"]


def test_el_rol_de_avisos_registra_sin_permiso_sobre_la_bandeja(clean):
    assert notices_problems(clean["notices"]) == []  # la 0010 no le dio permisos de más
    with clean["notices"].begin() as conn:
        conn.execute(text(NOTICE_SQL), {"h": secrets.token_hex(32)})
        with pytest.raises(DBAPIError, match="permission denied"):
            with conn.begin_nested():
                conn.execute(text("SELECT count(*) FROM notification_outbox"))
    assert [kind for kind, _, _ in _outbox(clean["owner"])] == ["notice"]


def test_nadie_puede_llamar_la_funcion_de_la_bandeja_directamente(clean):
    with clean["notices"].connect() as conn:
        with pytest.raises(DBAPIError):
            conn.execute(text("SELECT pp_notification_outbox()"))


# --- Rol del dashboard ---


def test_dashboard_solo_lectura_salvo_las_suscripciones(clean):
    engine = clean["dashboard"]
    assert dashboard_problems(engine) == []
    assert can_write_subscriptions(engine)
    store = SqlSubscriptionStore(engine)
    store.save(_sub(1))  # abre READ WRITE solo para esto
    assert store.exists(_sub(1).key) and store.count() == 1
    assert store.delete(_sub(1).key) and store.count() == 0
    for sql in (
        "INSERT INTO notification_outbox (kind, dedupe_key) VALUES ('closure_pending', 'x')",
        "UPDATE expenses SET description = 'x'",
        "DELETE FROM pockets",
    ):
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ WRITE"))
            with pytest.raises(DBAPIError, match="permission denied"):
                conn.execute(text(sql))


def test_dashboard_sin_read_write_explicito_no_escribe(clean):
    with clean["dashboard"].connect() as conn:
        with pytest.raises(DBAPIError, match="read-only"):
            conn.execute(
                text(
                    "INSERT INTO push_subscriptions (endpoint_sha256, endpoint, p256dh, auth) "
                    "VALUES (repeat('a',64), 'https://fcm.googleapis.com/x', :p, :a)"
                ),
                {"p": _sub(2).p256dh, "a": _sub(2).auth},
            )


def test_dashboard_detecta_permisos_de_mas(clean):
    role = clean["roles"]["dashboard"]
    with clean["owner"].begin() as conn:
        conn.execute(text(f'GRANT INSERT ON notification_outbox TO "{role}"'))
    try:
        assert "INSERT en la tabla notification_outbox" in dashboard_problems(clean["dashboard"])
    finally:
        with clean["owner"].begin() as conn:
            conn.execute(text(f'REVOKE INSERT ON notification_outbox FROM "{role}"'))


# --- Rol del notifier ---


def test_el_rol_del_notifier_pasa_y_detecta_de_mas_o_de_menos(clean):
    role = f'"{clean["roles"]["notifier"]}"'
    engine = clean["notifier"]
    assert notifier_problems(engine) == []
    with clean["owner"].begin() as conn:
        conn.execute(text(f"GRANT INSERT ON expenses TO {role}"))
        conn.execute(text(f"REVOKE UPDATE ON notification_outbox FROM {role}"))
    try:
        problems = notifier_problems(engine)
        assert "INSERT en la tabla expenses" in problems
        assert "falta UPDATE en la tabla notification_outbox" in problems
    finally:
        with clean["owner"].begin() as conn:
            conn.execute(text(f"REVOKE INSERT ON expenses FROM {role}"))
            conn.execute(text(f"GRANT UPDATE ON notification_outbox TO {role}"))


# --- De punta a punta ---


class FakeSender:
    def __init__(self):
        self.result = PushResult.SENT
        self.sent = []

    def send(self, subscription, message):
        self.sent.append((subscription.endpoint, message.title, message.body))
        return self.result


def _notifier(engine, **env):
    private, public = generate_vapid_keys()
    settings = load_notifier_settings(
        {
            "NOTIFIER_DATABASE_URL": "postgresql+psycopg://x@db/x",
            "PUSH_VAPID_PRIVATE_KEY": private,
            "PUSH_VAPID_PUBLIC_KEY": public,
            "PUSH_VAPID_SUBJECT": "https://dash.example",
            **env,
        }
    )
    notifier = build_notifier(settings, engine)
    sender = FakeSender()
    notifier._sender = sender
    return notifier, sender


def test_de_punta_a_punta(clean):
    owner = clean["owner"]
    SqlSubscriptionStore(clean["dashboard"]).save(_sub(3))
    anyio.run(
        lambda: _ledger(owner).add_expense(
            7_000, f"op-notif-{secrets.token_hex(4)}", pocket="Gustos", expense_date="2026-12-11"
        )
    )
    with owner.begin() as conn:
        conn.execute(text(NOTICE_SQL), {"h": secrets.token_hex(32)})

    notifier, sender = _notifier(
        clean["notifier"], NOTIFY_MANUAL_MOVEMENTS="true", APP_TIMEZONE="America/Costa_Rica"
    )
    notifier.run_once()
    titles = [title for _, title, _ in sender.sent]
    assert titles[0] == "Notificaciones activadas"
    assert "Gasto registrado" in titles  # manual, con la opción
    assert "Bolsa en negativo" in titles  # Gustos sin presupuesto en diciembre
    assert "Aviso bancario por revisar (BN)" in titles
    assert all("7 000" not in body for _, _, body in sender.sent)  # discreto por defecto
    assert [status for _, _, status in _outbox(owner)] == ["enviado", "enviado"]
    with owner.connect() as conn:
        row = conn.execute(
            text("SELECT welcomed, failures, last_success_at FROM push_subscriptions")
        ).one()
    assert row.welcomed and row.failures == 0 and row.last_success_at is not None

    # Un celular que quitó el permiso: el servicio responde 410 y la suscripción se borra
    with owner.begin() as conn:
        conn.execute(text(NOTICE_SQL), {"h": secrets.token_hex(32)})
    sender.result = PushResult.GONE
    notifier.run_once()
    assert SqlSubscriptionStore(clean["dashboard"]).count() == 0
    assert _outbox(owner)[-1][2] == "fallido"


def test_cierre_pendiente_una_sola_vez(clean):
    store = SqlNotifierStore(clean["notifier"])
    assert store.add_closure_pending("2026-11") is True
    assert store.add_closure_pending("2026-11") is False
    assert _outbox(clean["owner"]) == [("closure_pending", None, "pendiente")]
