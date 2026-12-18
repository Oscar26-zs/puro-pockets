# Notificaciones al celular (Web Push)

**Rama:** `dashboard-pwa` · **Fecha:** 2026-12-18 · **Estado:** implementado, sin commits
**Decisión del propietario (2026-12-18):** opción 1, Web Push en la PWA instalada (Android e iOS),
con implementación inmediata. Las decisiones que no se alcanzaron a confirmar van marcadas
**[PROPUESTO]**, con el valor por defecto más conservador.

## 1. Qué resuelve

El propietario recibe en el celular un aviso cuando se registra algo en Puro Pockets, sobre todo
lo que se registra **sin él** (los avisos bancarios del Hito 12), y las alertas que piden acción:
bolsa en negativo (RN-38) y cierre pendiente (RN-49, RN-51).

No cambia ninguna regla de negocio. No mueve ni calcula dinero: solo lee lo registrado y avisa.
Aviso pendiente → acción del propietario con Claude (RN-74): la notificación no resuelve nada.

## 2. Qué se anuncia

| Evento | Cuándo | Opción |
|---|---|---|
| Gasto o ingreso registrado por un aviso bancario | Siempre | — |
| Aviso bancario que requiere atención o posible salario | Siempre | — |
| Bolsa en negativo tras un gasto (de cualquier origen) | Siempre | — |
| Cierre de mes pendiente | Una vez por mes | — |
| Gasto, ingreso o transferencia registrado con Claude | Solo con la opción | `NOTIFY_MANUAL_MOVEMENTS=false` **[PROPUESTO]** |
| Bienvenida al activar en un celular | Una vez por celular | — |

- No se anuncian las anulaciones, ni un aviso ya registrado (lo anuncia su gasto o ingreso).
- **Contenido [PROPUESTO]:** discreto por defecto (`NOTIFY_SHOW_AMOUNTS=false`): referencia y tipo,
  sin montos ni comercios, porque se lee en la pantalla bloqueada. Con `true`: monto, comercio y bolsa.
- Tocar la notificación abre Pockets en Movimientos o Bolsas (`/#movimientos`, `/#bolsas`; el `#` se
  borra al abrir: en la URL solo queda el mes).

## 3. Criterios de aceptación

1. Cada gasto, ingreso, transferencia y aviso deja un evento en la bandeja **en la misma
   transacción**; si el registro se revierte, el evento también. Incluye lo que registra el rol
   `pp_notices`, sin darle permisos nuevos.
2. El dashboard sigue sin poder escribir datos de negocio; solo escribe en `push_subscriptions` y
   solo abriendo `READ WRITE` de forma explícita.
3. Solo se aceptan suscripciones de servicios de push conocidos (Google, Apple, Mozilla, Microsoft),
   por HTTPS; nunca se envía a otra dirección (evita usar el servidor contra otros sitios).
4. Sin Access y sin sesión no se puede suscribir, consultar ni desactivar (403 / 401); otro origen
   → 403; máximo 10 celulares.
5. El mensaje va cifrado de punta a punta (RFC 8291) y firmado con VAPID (RFC 8292).
6. Una suscripción vencida (404/410) se borra; los fallos temporales se reintentan.
7. Los registros de los servicios no tienen montos, comercios, textos ni direcciones de push.
8. Los servicios arrancan solo con su rol propio y sin permisos de más (comprobación al arrancar).
9. El service worker no intercepta peticiones ni usa caché (`check-bundle.mjs` lo verifica).
10. Migración `0010` que conserva los datos; downgrade protegido si hay celulares suscritos.

## 4. Plan técnico

### Recorrido

```
registro (mcp / notices) ──disparador──► notification_outbox ──► notifier ──► Google/Apple ──► sw.js
                                            (misma transacción)    (cifra y firma)              (muestra)
celular ──► dashboard POST /api/push/subscribe ──► push_subscriptions ◄── notifier (lee, borra vencidas)
```

### Esquema (migración `0010_notifications`)

- `push_subscriptions`: `endpoint_sha256` (PK, sin secuencia), `endpoint` (HTTPS ≤ 2048),
  `p256dh`, `auth` (base64url, con CHECK), `welcomed`, `failures`, `created_at`, `last_success_at`.
- `notification_outbox`: `id` (identidad), `kind` (`expense|income|transfer|notice|closure_pending`),
  `ref_id`, `dedupe_key` (única; `cierre:AAAA-MM`), `status`
  (`pendiente|enviado|omitido|fallido`), `attempts`, `created_at`, `processed_at`. **Sin montos ni
  textos**: el mensaje se arma al enviar, leyendo el registro.
- Función `pp_notification_outbox()` SECURITY DEFINER (`search_path` fijo, sin EXECUTE para PUBLIC)
  y disparadores `AFTER INSERT` en `expenses`, `incomes`, `transfers` y `bank_notices`.
- Downgrade: se niega si hay suscripciones salvo `ALLOW_DESTRUCTIVE_DOWNGRADE=true`. La bandeja no
  se protege (historial operativo; protegerla bloquearía el downgrade de toda base con movimientos).

### Componentes

| Pieza | Archivo |
|---|---|
| Validación y textos (puro) | `src/puro_pockets/domain/notifications.py` |
| Cifrado, VAPID y envío | `src/puro_pockets/notifier/webpush.py` (`http-ece` + `pyjwt` + `urllib`) |
| Bandeja → mensajes → envío | `src/puro_pockets/notifier/worker.py` |
| Servicio | `src/puro_pockets/notifier/__main__.py`, `config.py`, `role.py` |
| SQL | `src/puro_pockets/db/push_store.py` |
| API del dashboard | `GET /api/push`; `POST /api/push/status`, `/subscribe`, `/unsubscribe` |
| Frontend | `web/public/sw.js`, `web/src/lib/push.ts`, campana en `shell.tsx` |
| Roles | `scripts/create_notifier_role.sql` (nuevo), `scripts/create_dashboard_role.sql` (+1 GRANT) |
| Claves | `scripts/generate_vapid_keys.py` |
| Compose | servicio `notifier` (perfil `notifier`), `PUSH_VAPID_PUBLIC_KEY` en `dashboard` |

### Decisiones técnicas

- **Bandeja con disparadores** (no en cada servicio): cubre a Claude y a los avisos bancarios sin
  tocar la lógica de dinero ni los almacenes en memoria, y es atómica con el registro.
- **`http-ece` en vez de `pywebpush`**: misma biblioteca de cifrado (Mozilla), sin arrastrar
  `aiohttp` ni `requests`. Firma con `pyjwt` (ya en el proyecto) y POST con `urllib`.
- **Rol del dashboard**: se mantiene `default_transaction_read_only = on`; solo `save` y `delete`
  abren `SET TRANSACTION READ WRITE`. Sin el GRANT nuevo, el dashboard funciona igual y no ofrece
  las notificaciones.
- **Bolsa en negativo**: se calcula con `LedgerService.get_summary` (las mismas cifras de las tools).
- **Cierre pendiente**: el notifier lo revisa cada hora y lo anota una vez por mes (`dedupe_key`).
- **Entrega**: sin celulares suscritos → `omitido`; si un celular lo recibió → `enviado`; si todos
  fallan temporalmente → reintento hasta 10; 404/410 → borra la suscripción; 5 rechazos → la borra.
- **Salud**: archivo de latido (`/tmp/notifier-heartbeat`) que el ciclo toca; Compose lo revisa.

### Variables

`NOTIFIER_DATABASE_URL`, `PUSH_VAPID_PUBLIC_KEY`, `PUSH_VAPID_PRIVATE_KEY`, `PUSH_VAPID_SUBJECT`
(por defecto `https://<DASHBOARD_PUBLIC_HOSTNAME>`; nunca el correo del propietario sin pedirlo),
`NOTIFY_SHOW_AMOUNTS`, `NOTIFY_MANUAL_MOVEMENTS`, `NOTIFIER_POLL_SECONDS` (5), `PUSH_TTL_SECONDS` (24 h).

## 5. Autorrevisión contra la constitución

- Principio 3.1 y regla no negociable de aprobación explícita: no aplica, porque nada se registra
  ni se mueve. Las notificaciones solo informan.
- RN-38, RN-49, RN-51 y RN-74: se anuncian, sin cambiarlas.
- RN-73 (no guardar el correo completo): la bandeja no guarda textos del aviso; el comercio solo se
  lee de `bank_notices` al armar el mensaje y solo sale con `NOTIFY_SHOW_AMOUNTS=true`.
- Privacidad: el contenido va cifrado; Google y Apple solo ven que llegó un mensaje. Se agrega a la
  lista de terceros por los que transita algo (sección de privacidad del plan técnico).
- Invariante 11.4: no se toca ningún monto. Sin reglas `RN-xx` nuevas ni modificadas.

## 6. Pendiente

- Confirmar los dos **[PROPUESTO]**: contenido discreto y registros manuales apagados.
- Probar en celulares reales: Android (Chrome) e iPhone instalado (iOS 16.4+), incluida la descarga
  de `sw.js` y del manifiesto detrás de Cloudflare Access.
