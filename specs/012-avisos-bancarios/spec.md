# Feature Specification: Registro automático desde avisos bancarios

**Feature Branch**: por definir (el propietario no ha decidido el orden respecto del Hito 11; no se crea rama ni se hace commit sin su permiso)

**Created**: 2026-12-09

**Status**: Borrador para implementar (enmienda 2.0.0 de la constitución aprobada por el propietario el 2026-12-09: "Perfecto, haz el spec y el plan")

**Input**: User description (prompt del Hito 12 en `HITOS.md`): "El propietario quiere que los avisos
por correo de sus compras con tarjeta y transferencias SINPE de BAC, y de sus compras con tarjeta de
BN, se registren solos como gastos o ingresos extra pendientes, sin tener que escribirlos. Un correo
falso o repetido no debe crear ni duplicar un movimiento. Cada cuenta o tarjeta se asigna a una
bolsa, y lo que no se pueda registrar solo debe quedar visible para que lo revise. Incluye pruebas
automáticas que verifiquen los criterios de aceptación."

**Hito**: 12 (Registro automático desde avisos bancarios), según `HITOS.md` v0.15.

## Resumen de decisiones

**[DECIDIDO] por el propietario (conversación del 2026-12-09):**

- Solo **BAC** (compra con tarjeta, SINPE debitada, SINPE acreditada) y **BN** (compra con tarjeta).
  Las transferencias de BN llegan solo por SMS y siguen manuales; BCR y Banco Popular fuera (RN-60).
- Registro **sin pedir confirmación** si el aviso pasa la verificación (RN-61, RN-63, decisión #13).
  Nunca reparte, mueve dinero entre bolsas ni cierra un mes.
- La bolsa sale de la cuenta IBAN o tarjeta (últimos 4 dígitos) asignada a una bolsa; lo desconocido
  queda "pendiente de clasificar" o "requiere atención" (RN-65, decisión #16).
- Dólares con el tipo de cambio de venta del BCCR (RN-67, decisión #14).
- Un depósito que sea el salario espera al ritual de fin de mes (RN-66, RN-51).
- Recepción por Gmail (filtro) → Cloudflare Email Routing → Worker → servicio propio; sin API de Gmail.
  DKIM verificado por el servidor sobre el correo crudo (comprobado a mano con BAC y BN el 2026-12-09).

**[PROPUESTO] que se asumen para construir y se reportan al final (constitución 14.2):**

1. Posible duplicado = gasto manual vigente con mismo monto en colones, fecha y bolsa (RN-70).
2. Regla de salario = cuenta de destino + rango de monto + ventana de días del mes; nunca usa el
   concepto (RN-66).
3. Límite de antigüedad de 7 días entre la fecha del encabezado y la recepción (RN-72).
4. Reglas por comercio (texto contenido → categoría y, opcional, bolsa) (RN-65).
5. No se guarda el correo completo, solo campos y huella (RN-73).
6. Alertas en `get_summary` y dashboard (RN-74).
7. Cómo se resuelve un "posible salario": registrar como extra, vincular al ingreso base que el
   propietario registra en el ritual, o descartar (esta spec).
8. Orden del hito respecto del Hito 11 (el propietario lo decide más adelante; no bloquea esta spec).

## Alcance de esta entrega

Se entrega todo el Hito 12 en dos etapas independientes, para poder probar sin Cloudflare:

- **Etapa A (el núcleo y las tools):** parsers, reglas, tablas, casos de uso de ingreso y resolución,
  y las cinco tools. Se prueba alimentando el caso de uso con correos sintéticos ya verificados.
- **Etapa B (la puerta de entrada):** endpoint firmado, verificación DKIM/remitente/antigüedad, Email
  Worker y servicio en Compose.

## User Stories y criterios de aceptación

### US1 (P1): un aviso auténtico crea exactamente un movimiento
- Una compra de BAC o BN (CRC) crea un **gasto** en la bolsa de su fuente, fecha del comprobante
  (RN-64), sin categoría ("pendiente de clasificar") salvo regla por comercio (RN-65).
- Un SINPE debitado de BAC crea un gasto; uno acreditado crea un **extra pendiente** "sin asignar"
  (RN-63), con el concepto (≤120, sin interpretar) como descripción (RN-68). Nunca se reparte solo.
- El movimiento es el mismo que crearían `add_expense` / `register_extra_income` (mismas
  validaciones, disparadores e idempotencia), con `operation_id` derivado de la llave (RN-62).
- El aviso y su movimiento se guardan en una sola transacción; si algo falla, no queda ninguno.

### US2 (P1): nada falso ni repetido entra
- Mismo correo dos veces, o dos correos con la misma llave de RN-62, o con el mismo identificador de
  mensaje: un solo movimiento. Dos avisos iguales **simultáneos**: un solo movimiento (la base lo
  resuelve con los índices únicos).
- Remitente no permitido, firma DKIM inválida, firma solo de un tercero (`amazonses.com`), cuerpo
  alterado o HMAC/marca de tiempo inválidos: no se crea nada y **no se guarda** el correo; solo se
  cuenta (sin datos) en los registros (RN-69).
- Anular un movimiento automático y recibir otra vez su aviso no lo registra de nuevo (RN-71).

### US3 (P1): lo que no cuadra queda visible
Un aviso auténtico que no puede registrarse solo queda en **requiere atención** con motivo, sin crear
movimiento y sin borrarse (RN-69): formato no reconocido, fuente desconocida, bolsa archivada, mes
cerrado (RN-64), posible duplicado (RN-70), datos no válidos, demasiado antiguo (RN-72), sin tipo de
cambio (RN-67). Un SINPE acreditado que cumple la regla de salario queda "posible salario" y no crea
ingreso (RN-66). `get_summary` informa cuántos hay (RN-74).

### US4 (P2): configurar fuentes, reglas y salario
- `manage_bank_sources`: asignar cuenta IBAN o tarjeta (banco + últimos 4) a una bolsa; una fuente
  activa no puede estar en dos bolsas; desactivar (no se borran). Solo se guardan 4 dígitos (RN-73).
- `manage_merchant_rules`: crear, listar y desactivar reglas por comercio.
- `manage_salary_rule`: ver, definir o quitar la regla única de salario.

### US5 (P2): resolver avisos por tool
- `list_bank_notices` lista por estado (`N-n`); `resolve_bank_notice` registra, vincula o descarta
  con **vista previa y aprobación explícita** (principio 3.2), igual que las demás escrituras.
- Registrar un aviso corregido usa los mismos casos de uso y respeta mes cerrado y bolsa activa.

### US6 (P2): dólares
Un aviso en USD se convierte con el tipo de cambio de venta del BCCR de la fecha del comprobante, que
queda guardado en el movimiento. Sin respuesta del BCCR: "requiere atención", nunca otro tipo de cambio.

### Casos límite
- Referencia SINPE de longitud variable: se trata como texto.
- BN con `REF:` vacía: la llave usa banco + últimos 4 + autorización + fecha + monto.
- Aviso de una fuente desactivada: igual que fuente desconocida.
- Mes cerrado entre la recepción y el registro: la regla única de mes cerrado manda (la guardia de la
  transacción); pasa a "requiere atención".
- Interruptor `BANK_NOTICES_ENABLED=false`: el servicio responde 503 y no procesa nada.

## Fuera de alcance
BCR, Banco Popular, transferencias de BN, retiros, conexión por API con bancos, la API de Gmail,
guardar el correo completo, registrar ingresos base (salario) automáticamente.

## Reglas citadas
RN-04 a 06, RN-09, RN-32, RN-34, RN-44, RN-48, RN-51, RN-53, RN-57, RN-60 a RN-74, principios 3.1 (con
su excepción), 3.2, 10 y 11, decisiones #12 a #16, invariante 11.4, regla no negociable 5.

## Criterios de éxito (de HITOS.md, "Terminado cuando")
Los 12 de HITOS.md; se prueban todos con avisos sintéticos. Los que dependen de correos reales y de
Cloudflare (primer punto de HITOS) los verifica el propietario en `verificacion.md`.
