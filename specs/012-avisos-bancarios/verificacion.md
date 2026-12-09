# Verificación del Hito 12: registro automático desde avisos bancarios

**Fecha:** 2026-12-09 · **Rama:** `hito-12-avisos-bancarios` (sin commits) · **Equipo:** Windows 11,
Docker Desktop

**Leyenda:** ✅ Claude = verificado por Claude en esta sesión · 👤 Propietario = te toca a ti.
Todos los correos usados son **sintéticos** (`tests/notice_samples.py`), firmados en la prueba con
llaves generadas y DNS simulado (`tests/dkim_kit.py`). Nada se ejecutó contra la base del homelab,
contra Cloudflare ni con correos reales.

## 1. Pruebas automáticas ✅ Claude

- `uv run ruff check src tests migrations` y `ruff format --check`: limpios.
- `uv run pytest tests/unit`: **821 passed**.
- `uv run pytest tests/integration`: **110 passed, 1 failed**. La falla es
  `test_transfers_sql_store.py::test_archivar_y_transferir_hacia_ella_a_la_vez` (Hito 8), el
  interbloqueo intermitente ya documentado en la verificación del Hito 10 (2 de 4 corridas aisladas
  fallan; este hito no toca transferencias ni archivado).
- `web`: `tsc --noEmit`, `eslint --max-warnings 0` y `vitest` (**21 pruebas**, con 3 aserciones
  nuevas de los textos de alerta): en verde.
- **138 pruebas nuevas** en este hito: parsers 20, servicio 56, tools 6, verificación 17,
  endpoint y configuración 13, almacén SQL 14, rol `pp_notices` 8, migración 0009 3, dashboard 1.
- La firma HMAC del Worker (JS, `crypto.subtle`) y la de Python dan el mismo hex para el mismo
  cuerpo (comprobado con Node 22).
- `docker compose --profile notices config`: válido.

| Criterio | Positivas | Negativas | Pruebas |
|---|---|---|---|
| Lectura (RN-60) | compra BAC, SINPE débito y crédito BAC, compra BN (texto y HTML); meses en español, a.m./p.m., coma o punto decimal | formato distinto, tipo de transacción que no es compra, débito y crédito a la vez → "formato no reconocido" | `test_bank_notice_parsers` |
| Verificación (RN-61, RN-69) | firma del banco; firma del banco + de tercero | remitente falso firmado por su dominio; remitente del banco firmado por otro; **solo firma de tercero (SES)**; sin firma; **cuerpo alterado**; `From` alterado; llave desconocida; firma con `l=`; firma que no cubre `From`; dos `From`; > 1 MB; basura | `test_notices_verify` |
| Puerta HTTP | 200 con estado y `N-n`; repetido → `duplicado` | apagado → 503 sin leer; sin Access o token malo → 403; HMAC malo, viejo (±5 min) o de otro secreto → 401; > 1 MB → 413; no auténtico → 422 contado; **nada de eso guarda** | `test_notices_app` |
| Sin datos en respuestas y registros (RN-73) | `Aviso N-n: banco tipo estado motivo`; `No auténtico: motivo total` | ni monto, ni comercio, ni concepto, ni últimos 4 en respuesta ni registros | `test_notices_app`, `test_bank_notice_service` |
| Duplicados (RN-62) | — | mismo correo dos veces; otro Message-ID con la misma llave; SINPE por dos caminos; anular y recibir otra vez; **4 hilos con la misma llave → 1 movimiento** | servicio, `test_notices_sql_store` |
| Decisión (RN-63 a RN-72) | compra → gasto en la bolsa de su fuente; crédito → extra pendiente; regla por comercio | fuente desconocida o inactiva, bolsa archivada, mes cerrado (también en carrera), USD sin tipo de cambio, > 7 días, posible duplicado de gasto manual, posible salario | servicio, SQL |
| Resolución | registrar, vincular, descartar con vista previa + `preview_token` + `operation_id`; repetir da la misma respuesta | estado ya resuelto, token viejo, carrera de dos resoluciones | servicio, tools, SQL |
| Base de datos | disparador permite solo `requiere_atencion`/`posible_salario` → `registrado`/`descartado` | DELETE, cambiar datos, reabrir; CHECK de columnas; downgrade con avisos sin `ALLOW_DESTRUCTIVE_DOWNGRADE` | SQL, migraciones |
| Rol `pp_notices` | el script crea un rol que pasa la comprobación y registra un aviso completo por HTTP en Postgres real | UPDATE, DELETE, leer `oauth_*`, insertar en `pockets` → error; con permisos de más la comprobación los nombra | `test_notices_role` |
| Dashboard (RN-74) | alertas "N avisos bancarios requieren atención" y "N posibles salarios por revisar" | sin permiso sobre `bank_notices`: el resumen responde igual, sin esa alerta | `test_dashboard_api`, `test_dashboard_readonly`, vitest |

## 2. No verificado por Claude 👤 Propietario

1. **Formato real de la compra BAC.** El parser se escribió con la descripción del plan, no con un
   correo real. Prueba con un aviso real al encender; si no calza, queda "formato no reconocido"
   (no registra nada mal).
2. **Reenvío de BN con DKIM intacto** (el de BAC se comprobó el 2026-12-09).
3. **Cloudflare:** que `message.forward` funcione después de leer `message.raw` en el Worker, Access
   con service token frente a `notices`, y la confirmación de reenvío de Gmail por `BACKUP_TO`.
4. **Cliente del BCCR no implementado:** todo aviso en USD queda "requiere atención" (RN-67) hasta
   tener el token del servicio web y verificar el indicador de venta.
5. Ejecutar `scripts/create_notices_role.sql` y volver a ejecutar `scripts/create_dashboard_role.sql`
   en el homelab, tras `alembic upgrade head`.
