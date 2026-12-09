# Progreso del Hito 12 (para retomar)

- [x] Enmienda 2.0.0 (constitución), plan técnico 0.14 y HITOS 0.15 redactados; aprobada por el propietario el 2026-12-09
- [x] spec.md y plan.md con autorrevisión
- [x] Rama `hito-12-avisos-bancarios` (indicada por el propietario)

## Etapa A: núcleo y tools
- [x] Dominio `domain/bank_notices/`: modelo, texto, parsers BAC (compra, SINPE) y BN (compra), llave, decisión
- [x] Fixtures sintéticos de los tres formatos (compra BAC, SINPE débito/crédito, compra BN) y pruebas de parsers
- [x] Migración `0009_bank_notices` (tablas, índices, disparador, downgrade protegido). Los GRANT van en los scripts de rol, no en la migración
- [x] Almacén: `notices_store.py`, escritura atómica aviso + movimiento, fake en memoria
- [x] Servicio: `ingest` (estados y motivos), `resolve`, fuentes, reglas, regla de salario, protocolo `RateProvider`
- [ ] Cliente del BCCR (implementación de `RateProvider`): **pendiente**, necesita el token del propietario y verificar el servicio. Sin él, USD → "requiere atención"
- [x] Tools: `manage_bank_sources`, `manage_merchant_rules`, `manage_salary_rule`, `list_bank_notices`, `resolve_bank_notice`; `get_summary.pending_notices`
- [x] Pruebas unitarias (servicio, tools) e integración (duplicados, concurrencia, mes cerrado, anular y reenviar, migración con datos)
- [~] Invariante 11.4: comprobado (brecha 0) tras avisos en `test_notices_sql_store`; los avisos **no** se agregaron al generador aleatorio de `tests/synthetic.py`

## Etapa B: puerta de entrada
- [x] `notices/verify.py` (HMAC, tamaño, forma, remitente, DKIM alineado sin `l=`) con DNS simulado; la antigüedad la decide el dominio
- [x] Endpoint FastAPI, Access, interruptor, rol de BD (`pp_notices` + comprobación al arrancar), registros sin datos
- [x] Email Worker (`worker/avisos/`, con bandeja de respaldo) y servicio en Compose (perfil `notices`)
- [x] Pruebas: remitente falso, firma de tercero, cuerpo alterado, HMAC malo, correo viejo, 503 apagado, rol real en Postgres
- [x] Dashboard: alertas `notices_attention` y `possible_salary` (RN-74), GRANT SELECT de `bank_notices` a `puro_dashboard`

## Cierre
- [x] Docs: plan-tecnico 0.15, README (sección "Avisos bancarios"), `worker/avisos/README.md`, `.env.example`
- [x] Suite completa (pytest + ruff + web)
- [x] verificacion.md y reporte (con los [PROPUESTO])
- [ ] Propietario: revisar, decidir los [PROPUESTO], filtro de Gmail en cada cuenta, prueba de BN real, Cloudflare, token del BCCR y commits
