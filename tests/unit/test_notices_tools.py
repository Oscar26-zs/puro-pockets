"""Tools de los avisos bancarios por HTTP, en proceso, con OAuth (Hito 12; datos sintéticos)."""

import asyncio
import json
from datetime import UTC, date, datetime

import pytest
from starlette.testclient import TestClient

from puro_pockets.config import Settings
from puro_pockets.domain.auth import EventLimiter, LoginRateLimiter
from puro_pockets.domain.bank_notices.inbound import email_from_raw
from puro_pockets.domain.money import RateRange
from puro_pockets.mcp.server import AuthComponents, build_app, build_server
from puro_pockets.services.bank_notices import BankNoticeService
from puro_pockets.services.budget import BudgetService
from puro_pockets.services.health import HealthService
from puro_pockets.services.ledger import LedgerService
from puro_pockets.services.oauth import OAuthConfig, OwnerOAuthProvider
from puro_pockets.services.passwords import PasswordVerifier
from tests.notice_fakes import InMemoryNoticesStore
from tests.notice_samples import bac_purchase, bac_sinpe
from tests.unit.test_budget_tools import Session, _error_text
from tests.unit.test_oauth_http import BASE, CALLBACK, PASSWORD_HASH, RESOURCE, _full_flow, _mcp

TOOLS = {
    "manage_bank_sources",
    "manage_merchant_rules",
    "manage_salary_rule",
    "list_bank_notices",
    "resolve_bank_notice",
}
TODAY = date(2026, 12, 9)
RECEIVED = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
SENT = datetime(2026, 12, 4, 0, 50, tzinfo=UTC)


@pytest.fixture
def store():
    s = InMemoryNoticesStore()
    s.create_category("Comida", 1)
    return s


@pytest.fixture
def service(store):
    return BankNoticeService(
        store, today=lambda: TODAY, rate_range=RateRange(300, 1000), now=lambda: RECEIVED
    )


@pytest.fixture
def http(store, service):
    settings = Settings(
        database_url="postgresql+psycopg://u:p@127.0.0.1:1/x",
        public_hostname="mcp.puropockets.space",
    )
    provider = OwnerOAuthProvider(
        store=__import__("tests.fakes", fromlist=["InMemoryOAuthStore"]).InMemoryOAuthStore(),
        config=OAuthConfig(
            issuer_url=BASE, resource_url=RESOURCE, allowed_redirect_uris=(CALLBACK,)
        ),
        registration_limiter=EventLimiter(max_events=100, window_seconds=3600),
    )
    auth = AuthComponents(
        provider=provider,
        verifier=PasswordVerifier(PASSWORD_HASH),
        limiter=LoginRateLimiter(),
        registration_enabled=True,
    )
    budget = BudgetService(store, today=lambda: TODAY)
    ledger = LedgerService(store, today=lambda: TODAY, rate_range=RateRange(300, 1000))
    ledger.pending_notices = service.pending_summary
    server = build_server(
        HealthService(lambda: None, timeout_seconds=2), auth, budget, ledger, service
    )
    with TestClient(build_app(server, settings), base_url=BASE, follow_redirects=False) as client:
        yield client


@pytest.fixture
def mcp(http):
    _, token = _full_flow(http)
    return Session(http, token["access_token"])


def _ok(result: dict) -> dict:
    assert not result.get("isError"), result
    return result["structuredContent"]


def _ingest(service, raw: bytes):
    return asyncio.run(service.ingest(email_from_raw(raw, RECEIVED)))


def test_sin_token_401(http):
    assert _mcp(http, None).status_code == 401
    assert _mcp(http, "ppa_inventado").status_code == 401


def test_tools_publicadas_con_esquema_y_descripciones(mcp):
    tools = {t["name"]: t for t in mcp.request("tools/list")["result"]["tools"]}
    assert TOOLS <= set(tools)
    assert all("outputSchema" in tools[name] for name in TOOLS)
    assert "aprobación" in tools["resolve_bank_notice"]["description"]
    assert (
        "últimos 4"
        in tools["manage_bank_sources"]["inputSchema"]["properties"]["last4"]["description"]
    )
    summary = tools["get_summary"]["outputSchema"]["properties"]
    assert "pending_notices" in summary
    # el registro automático no es una tool: no hay forma de que Claude "registre un aviso"
    assert not {"ingest_notice", "register_bank_notice"} & set(tools)


def test_las_instrucciones_explican_los_avisos(http):
    _, token = _full_flow(http)
    init = _mcp(http, token["access_token"])
    data = next(json.loads(x[5:]) for x in init.text.splitlines() if x.startswith("data:"))
    instructions = data["result"]["instructions"]
    for text in ("RN-60", "manage_bank_sources", "pending_notices", "resolve_bank_notice"):
        assert text in instructions


def test_flujo_completo_por_http(mcp, service, store):
    added = _ok(
        mcp.call(
            "manage_bank_sources",
            action="add",
            bank="BAC",
            kind="card",
            last4="2620",
            pocket="Necesidades",
            operation_id="tool-src-0001",
        )
    )
    assert added["reference"] == "S-1" and added["items"][0]["pocket"] == "Necesidades"
    assert _ingest(service, bac_purchase(SENT)).outcome == "registrado"
    assert _ingest(service, bac_purchase(SENT, authorization="1", message_id="x")).outcome == (
        "requiere_atencion"  # "1" no es una autorización válida: datos no reconocidos
    )

    # un aviso de una fuente desconocida queda pendiente y get_summary lo avisa (RN-74)
    assert _ingest(service, bac_sinpe("debito", SENT, message_id="s1")).outcome == (
        "requiere_atencion"
    )
    summary = _ok(mcp.call("get_summary", month="2026-12"))
    assert summary["pending_notices"]["attention"] == 2
    listed = _ok(mcp.call("list_bank_notices"))
    target = next(i for i in listed["items"] if i["reason"] == "fuente_desconocida")
    assert target["notice_type"] == "sinpe_debito" and listed["open_count"] == 2

    preview = _ok(
        mcp.call(
            "resolve_bank_notice",
            reference=target["reference"],
            action="registrar",
            pocket="Gustos",
        )
    )
    assert preview["saved"] is False and preview["preview_token"] and store.expenses[1:] == []
    done = _ok(
        mcp.call(
            "resolve_bank_notice",
            reference=target["reference"],
            action="registrar",
            pocket="Gustos",
            confirm=True,
            preview_token=preview["preview_token"],
            operation_id="tool-res-0001",
        )
    )
    assert done["saved"] and done["movement"] == "G-2"
    assert _ok(mcp.call("get_summary", month="2026-12"))["pending_notices"]["attention"] == 1


def test_errores_en_espanol_sin_datos(mcp):
    result = mcp.call(
        "manage_bank_sources",
        action="add",
        bank="BAC",
        kind="card",
        last4="4111111111111111",
        pocket="Necesidades",
        operation_id="tool-src-0002",
    )
    assert result["isError"] and "últimos 4" in _error_text(result)
    assert "4111111111111111" not in _error_text(result)
    missing = mcp.call("resolve_bank_notice", reference="N-9", action="descartar", reason="xxx")
    assert missing["isError"] and "No existe el aviso" in _error_text(missing)
    no_op = mcp.call("manage_merchant_rules", action="add", pattern="ab", category="Comida")
    assert no_op["isError"] and "operation_id" in _error_text(no_op)


def test_reglas_y_salario_por_tool(mcp):
    _ok(
        mcp.call(
            "manage_bank_sources",
            action="add",
            bank="BAC",
            kind="iban",
            last4="3265",
            pocket="Ahorro",
            operation_id="tool-src-0003",
        )
    )
    rules = _ok(
        mcp.call(
            "manage_merchant_rules",
            action="add",
            pattern="super",
            category="Comida",
            operation_id="tool-rule-0001",
        )
    )
    assert rules["items"][0]["reference"] == "R-1"
    rule = _ok(
        mcp.call(
            "manage_salary_rule",
            action="set",
            source="S-1",
            min_amount=100_000,
            max_amount=900_000,
            day_from=28,
            day_to=3,
            operation_id="tool-sal-0001",
        )
    )
    assert rule["rule"]["day_from"] == 28
    decimals = mcp.call(
        "manage_salary_rule",
        action="set",
        source="S-1",
        min_amount=1.5,
        max_amount=9,
        day_from=1,
        day_to=2,
        operation_id="tool-sal-0002",
    )
    assert decimals["isError"]
