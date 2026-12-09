"""Servicio de avisos con su rol propio contra Postgres real (Hito 12, etapa B; sintético).

Base temporal propia y un rol único `pp_test_notices_<aleatorio>` creado con el mismo
`scripts/create_notices_role.sql` (solo cambia el nombre). Comprueba que con ese rol se registra un
aviso completo (aviso + gasto + clave en una transacción), que no puede modificar ni borrar, y
que la comprobación de arranque detecta permisos de más.
"""

import secrets
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from starlette.testclient import TestClient

from puro_pockets.db.notices_store import SqlNoticesStore
from puro_pockets.domain.money import RateRange
from puro_pockets.notices.app import build_app
from puro_pockets.notices.role import ensure_notices_role, role_problems
from puro_pockets.notices.verify import sign_request
from puro_pockets.services.bank_notices import BankNoticeService
from tests.dkim_kit import fake_dns, sign
from tests.integration.conftest import REPO_ROOT, reset_budget, temporary_database
from tests.notice_samples import bac_purchase

pytestmark = pytest.mark.integration

SCRIPT = (REPO_ROOT / "scripts" / "create_notices_role.sql").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
SECRET = b"r" * 48


class _Access:
    async def verify(self, token):
        return token == "ok"


@pytest.fixture(scope="module")
def world():
    role = f"pp_test_notices_{secrets.token_hex(4)}"
    password = secrets.token_urlsafe(24)
    with temporary_database(migrate=True) as (url, name):
        owner = create_engine(url)
        reset_budget(owner, name)
        owner_svc = BankNoticeService(
            SqlNoticesStore(owner), today=lambda: date(2026, 12, 9), rate_range=RateRange(300, 1000)
        )
        owner_svc._add_source(("BAC", "card", "2620", "Necesidades"), "role-src-0001")
        raw = owner.raw_connection()
        try:
            with raw.cursor() as cur:
                cur.execute(SCRIPT.replace("pp_notices", role))
                cur.execute(f"ALTER ROLE \"{role}\" PASSWORD '{password}'")
            raw.commit()
        finally:
            raw.close()
        role_url = make_url(url).set(username=role, password=password)
        engine = create_engine(role_url)
        try:
            yield {"owner": owner, "engine": engine, "role": role}
        finally:
            engine.dispose()
            owner.dispose()
    admin = create_engine(make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
    finally:
        admin.dispose()


def _grant(world, sql: str) -> None:
    with world["owner"].begin() as conn:
        conn.execute(text(sql.format(role=f'"{world["role"]}"')))


def test_el_rol_del_script_pasa_la_comprobacion(world):
    assert role_problems(world["engine"]) == []
    ensure_notices_role(world["engine"])


def test_con_el_rol_se_registra_un_aviso_de_punta_a_punta(world):
    svc = BankNoticeService(
        SqlNoticesStore(world["engine"]),
        today=lambda: date(2026, 12, 9),
        rate_range=RateRange(300, 1000),
        now=lambda: NOW,
    )
    app = build_app(
        enabled=True,
        ingest=svc.ingest,
        hmac_secret=SECRET,
        access=_Access(),
        dnsfunc=fake_dns("baccredomatic.cr"),
        now=lambda: NOW,
    )
    raw = sign(bac_purchase(NOW - timedelta(hours=3)), "baccredomatic.cr")
    ts = str(int(NOW.timestamp()))
    headers = {
        "cf-access-jwt-assertion": "ok",
        "x-pp-timestamp": ts,
        "x-pp-signature": sign_request(SECRET, ts, raw),
    }
    with TestClient(app) as client:
        first = client.post("/inbound", content=raw, headers=headers)
        again = client.post("/inbound", content=raw, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "registrado"
    assert again.json()["status"] == "duplicado"
    with world["owner"].connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM bank_notices")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM expenses")).scalar() == 1


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE expenses SET description = 'x'",
        "DELETE FROM incomes",
        "UPDATE bank_notices SET status = 'descartado'",
        "SELECT count(*) FROM oauth_clients",
        "INSERT INTO pockets (name, behavior) VALUES ('X', 'consumo')",
    ],
)
def test_el_rol_no_modifica_borra_ni_lee_oauth(world, sql):
    with pytest.raises(DBAPIError), world["engine"].begin() as conn:
        conn.execute(text(sql))


def test_la_comprobacion_detecta_permisos_de_mas(world):
    _grant(world, "GRANT UPDATE ON expenses TO {role}")
    _grant(world, "GRANT SELECT ON oauth_clients TO {role}")
    try:
        problems = role_problems(world["engine"])
        assert "UPDATE en la tabla expenses" in problems
        assert "SELECT en la tabla oauth_clients" in problems
    finally:
        _grant(world, "REVOKE UPDATE ON expenses FROM {role}")
        _grant(world, "REVOKE SELECT ON oauth_clients FROM {role}")
    assert role_problems(world["engine"]) == []
