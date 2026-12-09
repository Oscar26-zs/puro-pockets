# Progreso del Hito 12 (para retomar)

- [x] Enmienda 2.0.0 (constitución), plan técnico 0.14 y HITOS 0.15 redactados; aprobada por el propietario el 2026-12-09
- [x] spec.md y plan.md con autorrevisión
- [ ] Rama (el propietario decide el orden respecto del Hito 11; no crear sin permiso)

## Etapa A: núcleo y tools
- [ ] Dominio `domain/bank_notices/`: modelo, texto, parsers BAC (compra, SINPE) y BN (compra), llave, decisión
- [ ] Fixtures sintéticos de los tres formatos (compra BAC, SINPE débito/crédito, compra BN) y pruebas de parsers
- [ ] Migración `0009_bank_notices` (tablas, índices, disparador, grants, downgrade protegido)
- [ ] Almacén: `notices_store.py`, escritura atómica aviso + movimiento, fake en memoria
- [ ] Servicio: `ingest` (estados y motivos), `resolve`, fuentes, reglas, regla de salario, `RateProvider`
- [ ] Tools: `manage_bank_sources`, `manage_merchant_rules`, `manage_salary_rule`, `list_bank_notices`, `resolve_bank_notice`; `get_summary.pending_notices`
- [ ] Pruebas unitarias (servicio, tools) e integración (duplicados, concurrencia, mes cerrado, anular y reenviar, migración con datos)
- [ ] Invariante 11.4 con avisos en el generador

## Etapa B: puerta de entrada
- [ ] `notices/verify.py` (HMAC, tamaño, remitente, DKIM alineado, antigüedad) con DNS simulado
- [ ] Endpoint FastAPI, Access, interruptor, rol de BD, registros sin datos
- [ ] Email Worker (`worker/avisos/`) y servicio en Compose (perfil `notices`)
- [ ] Pruebas: remitente falso, firma de tercero, cuerpo alterado, HMAC malo, correo viejo, 503 apagado

## Cierre
- [ ] Docs: plan-tecnico, HITOS, README, guía de operación (rol `pp_notices`, secretos, filtros de Gmail)
- [ ] Suite completa (pytest + ruff)
- [ ] verificacion.md y reporte (con los [PROPUESTO])
- [ ] Propietario: filtro de Gmail en cada cuenta, prueba de BN real, Cloudflare, revisión y commits
