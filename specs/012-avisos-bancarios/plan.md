# Implementation Plan: Registro automático desde avisos bancarios

**Branch**: por definir | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

## Summary

Los avisos de BAC y BN se leen con funciones puras, se verifican (DKIM propio, remitente, llave
única) y se registran con los mismos casos de uso que las tools, sin confirmación pero sin repartir
ni mover dinero. Detalle de flujo, formatos y esquema: `docs/plan-tecnico.md` v0.14, sección "Avisos
bancarios" y 17 (no se repite aquí; este plan fija decisiones de implementación y los contratos).

## Technical Context

- Python 3.14 con uv; SQLAlchemy Core; psycopg síncrono vía `anyio.to_thread`; `mcp==2.3.0`.
- Nuevas dependencias: `dkimpy` (+ `dnspython`) para DKIM; `email` y `zoneinfo` de la biblioteca
  estándar; `httpx` ya existe (BCCR). Worker en JavaScript (`worker/avisos/`), fuera del paquete.
- PostgreSQL 18; Alembic `0009_bank_notices` (no se editan las anteriores).
- pytest: unitarias con el almacén en memoria (`tests/fakes.py`); integración en `pp_test_*`.

## Constitution Check

| Regla | Cumplimiento |
|---|---|
| Ningún dato real antes de autenticación | Hito 3 cerrado; pruebas sintéticas; los correos reales nunca entran al repositorio (regla no negociable 5). |
| Lógica de negocio en capa propia | `domain/bank_notices/` puro (sin red ni base): parsers, llave, reglas de bolsa/salario/duplicado/antigüedad. Servicio orquesta; almacén solo lee e inserta. |
| Invariante 11.4 con prueba | El generador sintético agrega gastos y extras creados por avisos; se verifica igual. |
| Pruebas en el hito | Unitarias, integración, concurrencia, migración, disparadores, autenticación del endpoint, registros; positivas y negativas. |
| Entrada externa no confiable (principio 11) | Orden de verificación fijo; nada se guarda de lo no auténtico. |
| Sin float | `Decimal` en todos los parsers; USD en centavos. |

## Decisiones técnicas

1. **Un solo camino de registro.** `services/bank_notices.py::BankNoticeService.ingest(verified)`
   recibe un `VerifiedEmail` (remitente, fecha del encabezado, message-id, cuerpo, huella) que ya
   pasó la etapa B. Etapa A prueba este método directo. Pasos: parsear → llave → fuente → reglas →
   decidir estado → una transacción que inserta el aviso y, si procede, el movimiento.
2. **Reutilizar los casos de uso.** El almacén de movimientos ya tiene la escritura atómica con
   guardia de mes cerrado y clave de operación. Se agrega a `LedgerStore` un método
   `record_expense_with_notice` / `record_extra_with_notice` que ejecuta la escritura del Hito 5/6
   **y** el INSERT de `bank_notices` en la misma transacción (no se duplica la lógica: se llama a la
   misma función interna de escritura con una conexión compartida). `operation_id = "N:" +
   sha256(dedupe_key)[:40]`, así un reintento devuelve el mismo resultado.
3. **Orden de decisión (dominio puro, `domain/bank_notices/decide.py`)**, devuelve estado y motivo:
   formato → datos válidos (RN-61.5) → antigüedad (RN-72) → fuente (desconocida/archivada) → mes
   cerrado → USD sin tipo de cambio → posible duplicado (solo gastos, RN-70) → posible salario
   (solo crédito, RN-66) → registrar. La llave ya vista (RN-62) se resuelve antes, en la base:
   `INSERT ... ON CONFLICT DO NOTHING` sobre `message_hash` y `dedupe_key`; si no inserta, responde
   `duplicado` sin crear nada, aunque el movimiento original esté anulado (RN-71).
4. **Concurrencia.** Los índices únicos son la defensa; la transacción pierde con
   `unique_violation` y el servicio responde `duplicado`. Orden de bloqueos: guardia de cierres
   (compartida) → bolsa → filas, igual que el resto (sin interbloqueos).
5. **Tipo de cambio BCCR.** Puerto `RateProvider` (protocolo) en el servicio; implementación `httpx`
   contra el servicio web del BCCR (se verifica el indicador de venta y credenciales al implementar;
   si no hay credenciales, USD va a "requiere atención"). En pruebas, un fake. Nunca se reutiliza un
   tipo de cambio anterior (decisión #14).
6. **Parsers** (`domain/bank_notices/bac.py`, `bn.py`, `text.py`): reciben `text` y devuelven
   `ParsedNotice | None`. `text.py` extrae `text/plain` o el texto visible del HTML (sin abrir
   enlaces ni imágenes) con `html.parser` de la biblioteca estándar. Meses abreviados en español,
   `America/Costa_Rica`, montos con `Decimal` (BAC punto decimal, BN coma decimal). Un correo que no
   calza exactamente con una plantilla da `None` → "formato no reconocido".
7. **Verificación (etapa B, `notices/verify.py`)**: HMAC+marca de tiempo → tamaño/MIME → `From`
   permitido → `dkim.verify` con todas las firmas, exige una con `d=` igual al dominio del remitente
   que firme `From` → antigüedad. DNS inyectable (en pruebas, llaves generadas). Fallo de 1 a 4: no
   se guarda, solo contador en el registro.
8. **Seguridad de la puerta.** Servicio aparte `notices` (FastAPI como el dashboard), perfil de
   Compose `notices`, rol de base de datos propio (`pp_notices`: INSERT/SELECT en `bank_notices`,
   `expenses`, `incomes`, `idempotency_keys`; SELECT en lo que lee; sin `oauth_*`). `BANK_NOTICES_ENABLED`
   por defecto `false`. Verificación de Cloudflare Access con el mismo módulo del dashboard
   (`api/access.py`), política de service token.
9. **Tools (etapa A).** Delgadas, en `mcp/notices_tools.py`, mismas convenciones (`domain_errors`,
   `operation_id`, errores en español sin montos). `get_summary` suma `pending_notices`
   (`requiere_atencion`, `posible_salario`); el dashboard lo lee con el rol de solo lectura (tabla
   `bank_notices` con GRANT SELECT a `pp_readonly`).
10. **Registros.** `Aviso N-n: banco=… tipo=… estado=… motivo=…`; `No auténtico: motivo=… total=n`.
    Sin montos, comercios, conceptos, direcciones ni IBAN.
11. **Privacidad.** Se guarda comercio/concepto (≤120), monto, fecha, últimos 4; no el correo, ni el
    titular, ni enlaces (RN-73). `raw_sha256` solo como huella.

## Delta de esquema (`0009_bank_notices`)

El del plan técnico v0.14 (sección 17): `bank_sources`, `bank_merchant_rules`, `bank_salary_rule`,
`bank_notices` con sus CHECK e índices únicos, más:

- Disparador `trg_bank_notices_guard`: sin DELETE; solo `requiere_atencion` o `posible_salario` →
  `registrado` o `descartado` (con movimiento y `resolved_at`); los datos del aviso no cambian.
- `GRANT` al rol `pp_readonly` (SELECT en `bank_notices`) y al rol `pp_notices` (si existe; se crea
  en la guía de operación, no en la migración).
- La migración conserva todos los datos; downgrade aborta si hay filas en las cuatro tablas, salvo
  `ALLOW_DESTRUCTIVE_DOWNGRADE=true`.

## Contrato de tools

Todas exigen OAuth vigente; errores `ToolError` en español sin montos. Referencia pública `N-<n>`.

- **`manage_bank_sources(action, bank?, kind?, last4?, pocket?, source?, operation_id?)`**:
  `action` = `list` | `add` | `deactivate`. `add`: `bank` BAC|BN, `kind` iban|card, `last4`, `pocket`
  activa. `deactivate`: por `source` (`S-n`). Para cambiar de bolsa: desactivar y agregar. Devuelve la
  lista. No mueve dinero (no pide vista previa).
- **`manage_merchant_rules(action, pattern?, category?, pocket?, rule?, operation_id?)`**: `list` |
  `add` | `deactivate` (`R-n`). `pattern` 2 a 40 caracteres; categoría existente; bolsa opcional
  activa.
- **`manage_salary_rule(action, source?, min_amount?, max_amount?, day_from?, day_to?,
  operation_id?)`**: `get` | `set` | `clear`. `source` es una fuente tipo `iban`; montos enteros en
  colones. Es una sola regla.
- **`list_bank_notices(status?, limit=20)`** → `N-n` con banco, tipo, fecha, monto, moneda, comercio o
  concepto, fuente, estado, motivo y movimiento creado. Por defecto, los que requieren atención o son
  posible salario. Máximo 100.
- **`resolve_bank_notice(reference, action, ..., confirm=false, preview_token?, operation_id?)`**:
  `action` = `registrar` (con correcciones opcionales de `pocket`, `category`, `amount`, `date`,
  `exchange_rate`) | `vincular` (un posible salario a un ingreso base `I-n` ya registrado con
  `add_income`) | `descartar` (con `reason`). Sin `confirm` devuelve la vista previa (qué se crearía,
  efecto en la bolsa) y una ficha; con `confirm=true` exige `operation_id` y la ficha. Un correo
  corregido se registra con los mismos casos de uso y la guardia de mes cerrado.
- **`get_summary`** (+`pending_notices`: `{attention, possible_salary, items:[N-n, motivo]}`).

## Project Structure

```
src/puro_pockets/
  domain/bank_notices/        # model, text, bac, bn, decide, rules (puro)
  domain/errors.py            # NoticeNotFound, NoticeNotResolvable, NoticeStateChanged
  services/bank_notices.py    # ingest, resolve, config (fuentes, reglas, salario), consultas
  db/notices_store.py         # tablas, inserción atómica con el movimiento, consultas
  db/ledger_store.py          # métodos de escritura compartida con el aviso
  mcp/notices_tools.py        # las cinco tools; get_summary con pending_notices
  notices/                    # etapa B: app.py (FastAPI), verify.py, dkim_dns.py, config.py, __main__
  services/rates.py           # RateProvider + cliente BCCR
worker/avisos/                # Email Worker (JS) y wrangler.toml
migrations/versions/0009_bank_notices.py
tests/fixtures/notices/       # correos SINTÉTICOS (nunca reales) y generador de firmas de prueba
```

## Autorrevisión (spec y plan contra la constitución)

- RN-60: solo tres plantillas; el resto "formato no reconocido". ✓ RN-61: cinco condiciones, en el
  orden fijo; DKIM propio con dominio alineado. ✓ RN-62: llave y message-id con índice único. ✓
- RN-63/principio 3.2: se registra sin confirmación solo lo que cumple RN-61; nunca reparte ni mueve
  (no hay llamada a `confirm_allocation` ni a transferencias). La resolución manual sí exige vista
  previa y aprobación. ✓ RN-64: fecha del comprobante, mes cerrado → atención por la guardia central. ✓
- RN-65/66/68: la bolsa viene de la fuente; el concepto no decide nada; el salario espera al ritual. ✓
- RN-67: BCCR; sin valor → atención. ✓ RN-69/71/72/73/74 como en la spec. ✓
- Principio 11: lo no auténtico no se guarda. Regla no negociable 5: fixtures sintéticos. ✓
- El rol de BD propio y el interruptor reducen la superficie del endpoint nuevo. ✓
- [PROPUESTO] revisados: ninguno contradice la constitución. El orden respecto del Hito 11 sigue
  abierto y no bloquea: la migración 0009 asume que el Hito 11 no añade migraciones; si las añade,
  se renumera la del hito que llegue después (decisión de implementación, no de negocio).
