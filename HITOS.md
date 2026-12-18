# Puro Pockets: hoja de ruta por hitos

**Versión:** 0.15 (borrador)
**Fecha:** 2026-12-09
**Fuentes de verdad:** reglas en `.specify/memory/constitution.md` (referenciadas como `RN-xx`); técnica en `docs/plan-tecnico.md`.
**Este documento define:** qué entrega cada hito, en qué orden y cuándo se considera terminado. No repite reglas de negocio ni el esquema de datos: los referencia.

---

## 1. Cómo se trabaja cada hito

Desde el Hito 9 (decisión del propietario, 2026-11-11), cada hito se documenta en una carpeta
`specs/NNN-nombre/` que Claude escribe directamente siguiendo este documento y la constitución, sin
ejecutar los comandos de Spec Kit (`/speckit-clarify`, `/speckit-tasks`, `/speckit-analyze`,
`/speckit-implement`). Las plantillas de `.specify/templates` sirven solo como formato.

```
Por cada hito:
spec.md  →  plan.md delgado (decisiones técnicas, delta de esquema y contrato de tools)
     →  autorrevisión contra la constitución  →  implementación de una vez
     →  verificacion.md y reporte final
```

- **Documentos:** `spec.md`, `plan.md` (con todo dentro; sin `research.md`, `data-model.md`,
  `contracts/` ni `quickstart.md`: si algo concreto lo exige, una sección corta en `plan.md`) y un
  `progreso.md` corto (lista de comprobación) para retomar si la sesión se interrumpe. Al terminar,
  `verificacion.md`.
- **Autorrevisión antes del código:** spec y plan se contrastan con la constitución (las `RN-xx`
  citadas, las cuatro reglas no negociables y lo [PROPUESTO]); lo que no cuadra se corrige. Si la
  contradicción está en una capa alta, se detiene el trabajo y se pregunta al propietario.
- **Implementación de una vez**, sin pedir confirmación, salvo ante una decisión [ABIERTO], una
  contradicción en una capa alta, una acción destructiva o la necesidad de credenciales.
- **Siguen obligatorios:** pruebas automáticas del hito (también las negativas), el invariante
  11.4, migración que conserva datos con downgrade protegido, registros sin montos y los
  [PROPUESTO] en el reporte.
- **Contexto:** se leen solo las secciones que el hito cita; durante el trabajo se corren las
  pruebas del área tocada, y la suite completa (pytest y ruff) una vez al terminar.
- El bloque **"Prompt para /speckit-specify"** de cada hito sigue siendo el texto de partida de su
  `spec.md`. Los Hitos 1 a 8 se hicieron con el flujo completo de Spec Kit.
- La spec dice **qué** entrega el hito y **cómo se comprueba**; las reglas se citan (`RN-52`), nunca se reescriben.
- Al cerrar cada hito se actualiza `docs/plan-tecnico.md` si cambió el esquema o la arquitectura.
- Un hito se cierra solo cuando se cumple su **"Terminado cuando"**.

### Principios de la hoja de ruta
1. Cada hito termina en algo **demostrable** (desde terminal o desde Claude).
2. Lo más incierto se valida **temprano** (acceso remoto y OAuth antes que las reglas de dinero).

Las reglas no negociables (datos reales, capa de negocio, invariante de integridad y pruebas por hito) están en la sección **Gobernanza** de `.specify/memory/constitution.md`.

---

## 2. Vista general

| # | Hito | Entrega principal | Reglas que cubre |
|---|---|---|---|
| 0 | Preparación del terreno | Herramientas instaladas, repo ordenado, constitución y plan técnico listos | (gobernanza) |
| 1 | Cimientos | Proyecto Python, Docker Compose con Postgres, migraciones, tool `ping` | (técnico) |
| 2 | Acceso remoto sin datos | Túnel con dominio propio, deploy en homelab, conector en claude.ai | (técnico) |
| 3 | Autenticación | OAuth: solo tú puedes usar el MCP | (seguridad) |
| 4 | Bolsas y porcentajes | Bolsas, porcentajes por mes, saldo inicial | RN-01 a 03, 10 a 12, 54 |
| 5 | Ingresos base y gastos | Reparto del salario, gastos, CRC/USD, anulación (**MVP**) | RN-02, 03, 08 (reparto), 31 a 34, 37, 38, 53, 55 a 57, 59 |
| 6 | Extras y gastos fijos | Reparto de extras recomendado por Claude, gastos fijos | RN-04 a 09, 35, 36 |
| 7 | Bolsas flexibles y metas | Crear y archivar bolsas con reajuste, metas | RN-13 a 25, 28, 29 |
| 8 | Transferencias | Mover dinero entre bolsas con registro | RN-39 a 44, 58; completa RN-18 |
| 9 | Cierre de mes | Déficits, sobrantes, cierre atómico y meses cerrados | RN-44, 46 a 53, 58; 6.5 |
| 10 | Dashboard | Estadísticas y gráficos, de solo lectura, detrás de Cloudflare Access | Sección 13 del plan técnico; muestra RN-06, 38, 48 a 50 y 53 |
| 11 | Operación y endurecimiento | Respaldos probados, monitoreo, revisión de seguridad | (no funcional) |
| 12 | Registro automático desde avisos bancarios (orden por confirmar) | Avisos por correo de BAC y BN registrados solos, con verificación y sin duplicados | RN-60 a 74; usa RN-04 a 06, 09, 32, 34, 44, 48, 51, 53, 57 |

El **MVP usable** llega al terminar el Hito 5: puedes cargar tu saldo inicial, registrar tu salario y tus gastos desde Claude y ver el estado de cada bolsa.

---

## 3. Decisiones que bloquean hitos

No hay decisiones pendientes que bloqueen hitos. La última (framework de la API del dashboard) se
resolvió en el Hito 10: FastAPI, registrado en `docs/plan-tecnico.md`.

**Por confirmar (no bloquea el Hito 11):** el orden del Hito 12 (registro desde avisos bancarios).
Está numerado 12 para no renumerar el Hito 11, pero como agrega un endpoint público nuevo, conviene
que el Hito 11 (revisión de seguridad) lo cubra: el propietario decide si el Hito 12 va antes. El
Hito 12 también exige que el propietario apruebe la enmienda 2.0.0 de la constitución y confirme los
puntos [PROPUESTO] de su sección 18.

---

## Hito 0: Preparación del terreno

**Tipo:** checklist manual, sin spec (es preparación, no una funcionalidad).

**Objetivo:** dejar listo el equipo, el repositorio y los dos documentos madre antes de escribir código.

### 0.1 Instalar las herramientas en tu equipo de desarrollo

| Herramienta | Para qué | Nota |
|---|---|---|
| **Git** | Control de versiones | Configura nombre y correo (`git config`). |
| **Docker Desktop** (con WSL 2 en Windows) | Correr Postgres y el MCP en contenedores | Verifica con `docker --version` y `docker compose version`. |
| **Python** (versión estable vigente, 3.12 o superior) | Lenguaje del proyecto | Verifica con `python --version`. |
| **uv** | Gestor de entornos y dependencias de Python | Alternativa: `venv` + `pip`. Decídelo ahora y no cambies. |
| **Claude Code** | Implementar las specs con IA | Se abre en la raíz del repo. |
| **Editor** (por ejemplo VS Code) | Revisar y editar | Opcional pero recomendado. |
| **Node.js LTS** | Solo para el MCP Inspector (herramienta de prueba de MCP) | Opcional. |
| **Cliente de Postgres** (DBeaver o `psql`) | Mirar las tablas | Opcional. |
| **Spec Kit** | Ya instalado en tu repo | No reinstalar. |

Consulta la documentación oficial de cada herramienta para el comando de instalación actual.

### 0.2 Ordenar el repositorio
- [ ] Mover `.specify/` y `.claude/` de la subcarpeta `puro-pockets/` a la **raíz del repo**, y eliminar la subcarpeta vacía.
- [ ] Verificar que `README.md` esté guardado en **UTF-8**.
- [ ] Crear `.gitignore` **antes** del siguiente commit. Debe excluir: `.env`, `*.dump`, `*.sql` con datos reales, volúmenes de Postgres, `.venv/`, `__pycache__/`.
- [ ] Crear `.env.example` (sin valores reales) para documentar las variables.
- [ ] Crear `CLAUDE.md` en la raíz con una instrucción corta: leer primero la constitución y el plan técnico antes de implementar cualquier cosa.

### 0.3 Estructura de carpetas objetivo

```
puro-pockets/                    (raíz del repositorio)
├── CLAUDE.md
├── README.md
├── HITOS.md
├── .gitignore
├── .env.example
├── .specify/                    (Spec Kit)
│   ├── memory/constitution.md   ← ÚNICA constitución
│   └── templates/overrides/plan-template.md   ← plan delgado por hito
├── .claude/skills/              (comandos de Spec Kit)
├── docs/
│   └── plan-tecnico.md          ← ÚNICO plan técnico
└── specs/                       (una carpeta por hito, creadas por Spec Kit)
```

La estructura del **código** se crea en el Hito 1.

### 0.4 Documentos madre
- [ ] Ejecutar `/speckit-constitution` con el contenido reorganizado de `docs/origen/CONSTITUCION-origen.md` (secciones 1 a 11 y 14) y una sección de **gobernanza** con las reglas de la sección 1 de este documento.
- [ ] Crear `docs/plan-tecnico.md` (secciones 12, 13, 15, 16 y 17 de `docs/origen/CONSTITUCION-origen.md` + stack decidido + enlace a este documento, sin copiar el mapa de hitos).
- [ ] Crear el override de `plan-template.md` (plan delgado).

**Terminado cuando:** las herramientas responden a sus comandos de versión, Claude Code abre el repo y ve las skills de Spec Kit, la constitución está ratificada (sin marcadores `[PLACEHOLDER]`) y el plan técnico existe.

---

## Hito 1: Cimientos

**Objetivo:** un proyecto Python que arranca con Docker, se conecta a Postgres, tiene migraciones y expone una tool de prueba por MCP en tu propia máquina.

### Entregables
- **Proyecto Python** con `pyproject.toml`, dependencias fijadas (`uv.lock`) y estructura en capas:

```
src/puro_pockets/
├── config.py          # configuración desde variables de entorno
├── db/                # conexión, sesión y modelos (SQLAlchemy)
├── domain/            # reglas puras: reparto, conversión, saldos (sin DB, sin MCP)
├── services/          # casos de uso con transacciones
└── mcp/               # servidor y tools (delgadas: validan y llaman a services)
migrations/            # Alembic
tests/
├── unit/
└── integration/
```

- **Docker Compose** con dos servicios: `db` (Postgres con volumen y healthcheck) y `mcp` (tu servidor). El puerto de Postgres atado a `127.0.0.1`.
- **Dockerfile** del servidor MCP.
- **Alembic** inicializado, con una primera migración base.
- **Tool `ping`** que confirma que el servidor está vivo y que la base responde.
- **Transporte Streamable HTTP** del servidor MCP, publicado solo en `127.0.0.1` (en el Hito 2 se expone por el túnel).
- **Calidad:** `pytest` (una prueba unitaria y una de integración), `ruff` para estilo.
- **CI básico en GitHub Actions:** `ruff` y pruebas unitarias en cada push.
- **Convención de idioma** de tablas y código, decidida y escrita en el plan técnico.

### Prompt para /speckit-specify
> El propietario necesita un proyecto base que le permita levantar con un solo comando el servidor MCP y la base de datos en su equipo, correr migraciones y comprobar desde un cliente MCP que una tool `ping` responde indicando que el servidor y la base de datos están operativos. Debe incluir pruebas automáticas y una verificación de estilo en cada push. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- `docker compose up` levanta la base y el MCP sin errores.
- `alembic upgrade head` corre limpio en una base vacía.
- Un cliente MCP local (el MCP Inspector o un cliente de prueba en Python) llama `ping` y recibe respuesta correcta.
- ruff y las pruebas unitarias pasan en GitHub Actions; las de integración pasan en el equipo de desarrollo.
- `docker stats --no-stream` muestra el consumo de memoria de los servicios `db` y `mcp` con todo levantado, y el valor queda anotado en `docs/plan-tecnico.md` como referencia para el homelab.
- Un tercero (o tú en seis meses) puede levantar el proyecto siguiendo solo el README.

---

## Hito 2: Acceso remoto sin datos

**Objetivo:** que Claude, desde el navegador y el celular, llame a tu servidor MCP en el homelab por una URL fija. **Sin datos reales todavía.**

### Entregables
- **Dominio:** DNS gestionado por Cloudflare (nameservers cambiados en Namecheap, con los registros existentes copiados y DNSSEC revisado).
- **Túnel con nombre** de Cloudflare hacia un subdominio fijo (`mcp.tudominio.com`), corriendo como contenedor en el Compose.
- **Despliegue en el homelab:** instalar Docker en el homelab, clonar el repo, crear `.env` real, `docker compose up -d`, política `restart: unless-stopped`.
- **Conector personalizado** agregado en claude.ai (Customize → Connectors).
- **Procedimiento de actualización** documentado: cómo traer cambios del repo y reiniciar.

### Prompt para /speckit-specify
> El propietario quiere llamar a la tool `ping` de su servidor MCP desde Claude en el navegador y en el celular, estando fuera de su casa. El servidor corre en su homelab y se publica en una URL HTTPS fija con su propio dominio. En este hito no se maneja información financiera. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Riesgos y mitigaciones
- El endpoint queda público sin autenticación: solo expone `ping`, sin datos. Si prefieres, apaga el túnel entre sesiones de prueba.
- Un corte de luz o de internet deja el servicio fuera de línea: verifica que arranque solo al volver.

### Terminado cuando
- Desde claude.ai, **usando datos móviles** (otra red), Claude llama `ping` y obtiene respuesta.
- Tras reiniciar el homelab, el servicio vuelve solo y el conector sigue funcionando **sin reconfigurarlo**.
- La URL no ha cambiado.

---

## Hito 3: Autenticación

**Objetivo:** que solo tú puedas usar el MCP. Es la puerta de seguridad antes de guardar cualquier dato real.

### Contexto técnico
El SDK de MCP para Python implementa el lado del **servidor de recursos** de OAuth 2.1: tu MCP valida los tokens que emite un servidor de autorización separado. El SDK verifica; **emitir los tokens es trabajo aparte**. Por eso este hito tiene una decisión de diseño importante.

### Entregables
- **Decisión del servidor de autorización**, resuelta con `/speckit-clarify`. Candidatos:
  - Un servidor de autorización mínimo y propio (login con contraseña de un solo usuario, hash seguro, flujo OAuth con PKCE, metadatos de descubrimiento y registro de cliente).
  - Un proveedor de identidad externo (más completo, pero pesado para el hardware del homelab).
- **Verificador de tokens** en el MCP: sin token válido, responde 401.
- **Compatibilidad comprobada con el conector de claude.ai**, incluida la URL de callback de OAuth de Claude y la opción de client ID/secret, según la documentación vigente de Anthropic.
- **Registro de accesos** y límite básico de intentos.
- **Gestión de secretos:** contraseña y claves fuera del repo, rotables.

### Prompt para /speckit-specify
> El propietario necesita que solo él pueda invocar las tools del servidor MCP. Al agregar el conector en Claude debe aparecer un inicio de sesión; sin sesión válida, las llamadas deben rechazarse. Debe poder desconectar y reconectar el conector, y revocar el acceso si lo necesita. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Una llamada a `/mcp` sin token recibe 401.
- Agregas el conector en claude.ai, inicias sesión, y `ping` funciona.
- Desconectar y reconectar el conector funciona.
- Un token inválido o vencido es rechazado.
- **A partir de aquí se permite guardar datos reales.**

---

## Hito 4: Bolsas y porcentajes

**Objetivo:** el esqueleto del presupuesto: bolsas, cómo se reparte el dinero por mes y el saldo con el que arrancas.

### Entregables
- **Tablas** (con migración): `bolsas`, `categorias`, `budget_month_allocations`, y el registro de ingresos necesario para el saldo inicial.
- **Lógica de dominio:** validación de que los porcentajes sumen 100 (RN-01), copia de porcentajes del mes anterior (RN-03), reparto en enteros con residuo en la última bolsa (RN-08), comportamientos `consumo` y `acumulable` (RN-10 a 12).
- **Datos iniciales:** las bolsas Necesidades (consumo), Ahorro (acumulable) y Gustos (consumo). Los porcentajes sugeridos (50 %, 30 % y 20 %) los guarda el propietario desde Claude; no se guardan automáticamente para ningún mes.
- **Tools:** `set_allocation`, `get_allocation`, `preview_initial_balance`, `load_initial_balance`, `list_bolsas`.
- **Saldo inicial** (RN-54): una sola vez, por montos explícitos, que no cuenta como ingreso del mes.
- **Prueba del invariante de integridad** (sección 11.4) contra datos sintéticos: este es el primer hito que registra dinero (gobernanza, regla no negociable 3).

### Prompt para /speckit-specify
> El propietario quiere definir sus bolsas de dinero (Necesidades, Gustos y Ahorro) y los porcentajes en que se reparte su ingreso cada mes, y cargar una vez el saldo con el que arranca, repartido por montos entre las bolsas. Los porcentajes deben sumar 100, quedar guardados por mes y poder cambiarse sin alterar meses anteriores. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Desde Claude defines Necesidades 50 %, Ahorro 30 % y Gustos 20 % para un mes, y la app rechaza una suma distinta de 100.
- Cargas un saldo inicial y `list_bolsas` muestra el saldo de cada bolsa.
- Cambiar los porcentajes del mes siguiente no modifica el mes anterior.
- Hay pruebas del reparto con residuo (por ejemplo, ₡10.001 entre tres bolsas suma exactamente ₡10.001).
- La prueba del invariante pasa con el saldo inicial.

---

## Hito 5: Ingresos base y gastos (MVP)

**Objetivo:** el ciclo diario de uso. Al terminar, la app ya sirve para llevar tus finanzas.

### Entregables
- **Tablas** (migración `0004_movements`, que conserva los datos del Hito 4): moneda, monto original, tipo de cambio y anulación en `incomes`; `expenses`; `idempotency_keys`.
- **Ingreso base:** el salario de fin de mes se asigna al mes siguiente (u otro mes indicado) y se reparte con los porcentajes de ese mes o heredados (sección 5.1 de la constitución; RN-02, 03, 08). Con vista previa (`preview_income`; sin `confirm` no guarda).
- **Gastos:** contra cualquier bolsa, con categoría opcional (RN-31 a 34). Categorías con bolsa por defecto.
- **Monedas:** colones y dólares; conversión a colones al registrar, con el tipo de cambio indicado por el propietario y guardado en el movimiento (RN-55 a 57, decisión #12). Sin `float`.
- **Sobregasto:** no se bloquea; se registra y se advierte (RN-37, 38).
- **Anulación con registro**, solo en mes abierto (RN-53, 59; el cierre de mes llega en el Hito 9). Incluye el saldo inicial, que después puede volver a cargarse (RN-54).
- **Cálculos oficiales** de bolsa de consumo y acumulable (sección 11.1 y 11.2).
- **Tools:** `preview_income`, `add_income`, `add_expense`, `void_transaction`, `get_bolsa_status`, `list_transactions`, `get_summary`, `top_categories`, `create_category`, `list_categories`.
- **Prueba del invariante de integridad** (sección 11.4), creada en el Hito 4, se extiende a ingresos repartidos, gastos, anulaciones y USD, ejecutada contra datos generados.
- **Idempotencia** en las tools que escriben (clave de operación `operation_id`).

### Prompt para /speckit-specify
> El propietario quiere registrar desde Claude su salario y sus gastos, en colones o dólares. El salario que entra a fin de mes se reparte entre las bolsas según los porcentajes del mes siguiente. Quiere ver cuánto lleva gastado y cuánto le queda en cada bolsa, ver en qué gasta más, y anular un movimiento mal registrado dejando constancia. Un gasto que excede una bolsa se registra igual y avisa. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Desde Claude: registras un salario y se reparte Necesidades 50 %, Ahorro 30 % y Gustos 20 % en el mes siguiente.
- Registras un gasto en dólares y queda convertido a colones con el tipo de cambio indicado.
- Un gasto que deja una bolsa en negativo se guarda y la respuesta advierte.
- Anulas un gasto, y desaparece de los cálculos pero sigue en el historial.
- Repetir la misma llamada no duplica el gasto.
- Un movimiento en USD sin tipo de cambio se rechaza.
- La migración conserva los datos del Hito 4 (el saldo inicial queda en colones) y su downgrade está protegido.
- La prueba del invariante pasa.
- **Prueba de uso real:** usas la app una semana con tus gastos verdaderos y anotas fricciones antes de seguir.

---

## Hito 6: Extras y gastos fijos

**Objetivo:** ingresos que no son salario, y gastos que se repiten cada mes.

### Entregables
- **Tablas** (migración `0005_extras_recurring`, que conserva los datos del Hito 5): `recurring_expenses`, `recurring_expense_amounts` y `expenses.recurring_id`; en `incomes` se reutilizan `kind = 'extra'` y `allocation_status` (solo un extra puede quedar pendiente).
- **Ingreso extra** en estado `pendiente` hasta confirmar el reparto, en el mes de su fecha, con moneda y tipo de cambio como en el Hito 5 (RN-04 a 09).
- **Tool de contexto** (`get_allocation_context`) que entrega a Claude solo agregados del mes: presupuesto vs. gastado por bolsa, fijos pendientes (los de USD aparte, sin convertir) y porcentajes de repartos anteriores. Claude propone bolsas y porcentajes; tú apruebas la vista previa y se confirma con `confirm_allocation` (con la ficha de esa vista previa). Instrucciones del servidor MCP que explican el flujo.
- **Gastos fijos:** plantillas con monto (con historial: un cambio vale desde el mes siguiente), moneda, día del mes, bolsa, categoría opcional y mes de inicio; se desactivan, nunca se borran (RN-35, 36). Se pagan con `add_expense` y `recurring`; un solo pago vigente por mes. Un fijo en USD exige el tipo de cambio de cada pago (decisión #12d).
- **Tools:** `register_extra_income`, `get_allocation_context`, `confirm_allocation`, `manage_recurring`, `list_pending_recurring`; `add_expense` acepta `recurring`.
- **Alerta de "sin asignar":** los extras pendientes aparecen en `get_summary` y `list_transactions` (cantidad, total en colones y los de USD aparte).
- **Invariante** (sección 11.4) extendido: extras pendientes fuera, repartidos dentro, anulaciones que revierten y pagos de fijos.

Los gastos fijos se recuerdan **bajo demanda** (`list_pending_recurring`), sin proceso programado: lo decidió el propietario al pedir el Hito 6 (2026-11-10), como recomendaba este documento.

### Prompt para /speckit-specify
> El propietario quiere registrar ingresos extra y que, en cada uno, Claude le proponga cómo repartirlo entre las bolsas según la situación del mes, para él confirmar o ajustar antes de guardar. También quiere registrar sus gastos fijos mensuales y saber cuáles ya pagó y cuáles faltan. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Registras un extra: queda pendiente y visible como "sin asignar".
- Claude propone un reparto razonable con base en el estado de tus bolsas, y al confirmar, la suma da exactamente el monto.
- Claude no confirma un reparto sin mostrarte la vista previa y esperar tu aprobación explícita; un reparto que no suma 100 o un extra ya repartido se rechazan.
- Registras un gasto fijo y `list_pending_recurring` muestra cuáles faltan en el mes.
- Pagas un fijo (en USD, con el tipo de cambio de ese pago) y deja de figurar como pendiente; un segundo pago del mismo mes se rechaza.
- La migración conserva los datos del Hito 5 y su downgrade está protegido.
- La prueba del invariante pasa.

---

## Hito 7: Bolsas flexibles y metas

**Objetivo:** crear bolsas nuevas en cualquier momento y asociar metas de ahorro a bolsas acumulables.

La decisión #11 (una sola meta activa por bolsa) quedó resuelta el 2026-11-11 (constitución 1.0.3).

### Entregables
- **Tablas** (migración `0006_pockets_goals`, que conserva los datos del Hito 6): `savings_goals` con el índice único parcial de una meta activa por bolsa (RN-22); `pockets.archived_at`.
- **Crear bolsa** con reajuste atómico de porcentajes, y estrategias proporcional, desde una bolsa o manual (RN-13, 14). Escribe el conjunto completo del mes objetivo; aplica desde el mes siguiente por defecto o desde el actual (RN-15), nunca un mes pasado. Ningún reparto ya guardado se recalcula.
- **Archivar bolsa** exigiendo saldo cero (RN-16 a 18) y redistribuyendo su porcentaje en el mes actual y en los futuros con porcentajes propios (RN-17); sus metas se archivan con ella. Una bolsa archivada no recibe gastos ni repartos. Para vaciarla se usará el Hito 8 (ver sus pruebas pendientes).
- **Metas:** objetivo asociado a una bolsa acumulable, sin dinero propio; avance calculado del saldo con la misma función de 11.2; estados y fecha de logro evaluados en la transacción de cada operación que sube un saldo; números del RN-28 para que Claude proyecte (RN-19 a 25, 28, 29; RN-26 y 27 derogadas, RN-30 resuelta).
- **Contexto del extra** (`get_allocation_context`) con las metas activas y su avance (RN-05).
- **Tools:** `preview_rebalance`, `create_bolsa`, `archive_bolsa`, `create_goal`, `get_goal_progress`, `update_goal`, con vista previa y ficha (`preview_token`) en crear y archivar.
- **Invariante** (sección 11.4): crear bolsas, reajustar porcentajes, archivar y crear o cambiar metas no altera ningún saldo.

### Prompt para /speckit-specify
> El propietario quiere crear bolsas nuevas (por ejemplo Emergencia o Viaje), y que al crearlas se le muestre cómo cambiarían los porcentajes para aprobarlos. Quiere definir metas de ahorro, como un viaje de ₡500.000 sin fecha obligatoria, ligadas a una bolsa de ahorro, y ver su avance según el saldo de esa bolsa. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Creas la bolsa Emergencia: la vista previa muestra el reajuste, al confirmar los porcentajes suman 100 y aplican desde el mes siguiente.
- Creas la meta "Viaje ₡500.000" en una bolsa acumulable y `get_goal_progress` muestra avance y faltante.
- La app rechaza crear una meta en una bolsa de consumo, y una segunda meta activa en la misma bolsa.
- La meta pasa a `lograda` al alcanzar el objetivo y se mantiene así aunque luego gastes de la bolsa.
- Archivar una bolsa con saldo distinto de cero se rechaza; una bolsa vacía se archiva, ningún mes de ahora en adelante le reparte y rechaza gastos.
- Claude no confirma una bolsa nueva ni un archivado sin mostrarte la vista previa y esperar tu aprobación explícita.
- La migración conserva los datos del Hito 6 y su downgrade está protegido.
- La prueba del invariante pasa, y también la de que el avance de una meta es el saldo de su bolsa.

---

## Hito 8: Transferencias entre bolsas

**Objetivo:** mover dinero entre bolsas con registro permanente, por ejemplo para cubrir un sobregasto.

RN-58 quedó decidida el 2026-11-11 (constitución 1.0.4). RN-45 está derogada.

### Entregables
- **Tabla `transfers`** (migración `0007_transfers`, que conserva los datos del Hito 7), con nombres en inglés, motivo y nota; inmutable: CHECK, claves foráneas ON DELETE RESTRICT y disparador que rechaza UPDATE y DELETE (RN-39 a 44, principio 3.4). Siempre en colones, con la fecha de hoy y el mes de esa fecha.
- **Transferir con vista previa:** `preview_transfer` no guarda nada; `transfer_between_bolsas` con `confirm=true` exige la ficha de la vista previa y guarda en una transacción que bloquea las dos bolsas y vuelve a validar lo disponible (RN-41, RN-42). Referencia `T-n`; `list_transactions` las incluye.
- **Presupuesto ajustado** frente al original (sección 9.1) en `get_bolsa_status`, `get_summary` y `get_allocation_context`, con una sola función de cálculo; % usado sobre el ajustado y el original como referencia.
- **Vista previa con aviso del efecto sobre metas** (RN-58); las metas se evalúan en la transacción de la transferencia (RN-24).
- **Sobregasto (RN-37):** la advertencia lista las bolsas con disponible o saldo según los cálculos nuevos y guía hacia `preview_transfer`.
- **Corrección de errores** mediante transferencia inversa (RN-43); no hay tools para anular ni editar.
- **Archivado de bolsas** completado: mover el saldo a otra bolsa permite archivarla (RN-18); el error lo indica sin montos.
- **Pruebas pendientes del Hito 7** que se completan aquí: (1) una bolsa con saldo se vacía con una transferencia y luego `archive_bolsa` la archiva; (2) una bolsa de consumo con disponible del mes se vacía igual y se archiva; (3) archivar una bolsa acumulable con meta activa tras vaciarla archiva la meta; (4) la vista previa de la transferencia avisa el efecto sobre la meta (RN-58).
- **Invariante** (sección 11.4): las transferencias no crean ni destruyen dinero (200 conjuntos sintéticos).
- **Tools:** `preview_transfer`, `transfer_between_bolsas`.

### Prompt para /speckit-specify
> El propietario quiere mover dinero de una bolsa a otra, por ejemplo para cubrir un gasto que excedió Gustos, viendo antes cómo quedarían ambas bolsas y qué efecto tendría sobre su meta de ahorro. Cada movimiento debe quedar registrado y no poder editarse ni borrarse. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Gustos queda en negativo, y con una transferencia desde Necesidades vuelve a cero, con el movimiento en el historial.
- No se puede mover más de lo disponible en la bolsa de origen.
- Mover dinero fuera de una bolsa con meta activa muestra el efecto en el avance.
- La prueba del invariante sigue pasando con transferencias.
- Puedes archivar una bolsa tras vaciarla con una transferencia.
- Dos transferencias simultáneas no sobregiran el origen (prueba de concurrencia contra Postgres).
- Una transferencia no se puede editar ni borrar, ni desde las tools ni directamente en la base.
- Claude no confirma una transferencia sin mostrarte la vista previa y esperar tu aprobación explícita.
- La migración conserva los datos del Hito 7 y su downgrade está protegido.

---

## Hito 9: Cierre de mes

**Objetivo:** el ritual de fin de mes: resolver déficits, decidir el destino de los sobrantes y cerrar.

RN-51 quedó decidida el 2026-11-11 (constitución 1.0.5).

### Entregables
- **Tablas** (migración `0008_month_closures`, que conserva los datos del Hito 8 y no cierra ningún mes): `month_closures` (mes `YYYY-MM`, estado, instante del cierre) y `closure_adjustments` (sobrante no destinado +, sobregasto no cubierto −), en inglés, con claves foráneas ON DELETE RESTRICT y disparadores que impiden reabrir y borrar; CHECK en `transfers`: mes distinto del de la fecha solo con el motivo `cierre_de_mes`.
- **Qué mes se cierra:** desde su último día, en orden (también los meses vacíos en medio) y sin extras pendientes; los fijos pendientes solo avisan.
- **Vista previa del cierre** (`preview_month_close`): sin propuesta, los datos (sobrante o déficit de cada bolsa de consumo, saldo y meta de cada acumulable, destino sugerido); con la propuesta de Claude, el resultado, el efecto en las metas (RN-58), lo no destinado, el sobregasto no cubierto y la ficha. La app no recomienda.
- **Cierre atómico** (`close_month`): cubre déficits primero (con sobrantes de consumo y, solo si ya están usados y con aprobación explícita, con saldo acumulable), luego envía sobrantes a acumulables o los registra como no destinados (RN-46 a 52); exige la ficha, se recalcula dentro de la transacción con las bolsas bloqueadas y evalúa las metas.
- **Meses cerrados:** una sola regla (un mes cerrado o anterior al último cerrado) que usan todas las tools de los Hitos 4 a 8: sin gastos, ingresos, extras, repartos, transferencias, anulaciones ni cambios de porcentajes (RN-44, 48, 53). Sin tool para reabrir: una corrección posterior va a un mes abierto.
- **Alerta de cierre pendiente** (RN-49) en `get_summary` y `list_bolsas`.
- **Ritual de fin de mes** en las instrucciones del servidor (RN-51): cierre, salario del mes siguiente y porcentajes.
- **Destino de sobrante sugerido** (6.5) con `set_surplus_destination`.
- **Invariante** (sección 11.4) con cierres: 200 conjuntos sintéticos; cerrar no cambia la suma total de dinero.
- **Tools:** `preview_month_close`, `close_month`, `set_surplus_destination`.

### Prompt para /speckit-specify
> A fin de mes, el propietario quiere ver los déficits y sobrantes de sus bolsas de consumo, recibir una propuesta de cómo cubrir déficits y a dónde enviar los sobrantes, confirmarla o cambiarla, y cerrar el mes de forma que lo cerrado no pueda modificarse. Las bolsas de consumo empiezan el mes siguiente en cero. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Un mes con un déficit y un sobrante se cierra, y el sobrante cubre el déficit.
- Un sobrante enviado a una bolsa acumulable aparece en su saldo.
- Un sobrante sin destino queda como "no destinado" y el invariante sigue cuadrando.
- Si algo falla a mitad del cierre, no queda nada a medias.
- Un mes cerrado rechaza gastos, ingresos, extras, repartos, transferencias y anulaciones, desde las tools y dentro de la transacción; un cierre no se reabre ni se borra, ni siquiera directamente en la base.
- Las bolsas de consumo del mes siguiente empiezan en cero.
- Un mes no se cierra antes de su último día, fuera de orden, dos veces ni con extras pendientes.
- Un déficit sin sobrantes de consumo puede cubrirse desde una acumulable solo con aprobación explícita; si no, queda como sobregasto no cubierto y el mes se cierra igual.
- Claude no cierra un mes sin mostrarte la vista previa y esperar tu aprobación explícita; si el estado cambió desde la vista previa, se rechaza.
- Un gasto del mes que llega mientras se cierra no queda dentro de un mes cerrado, y no hay interbloqueos (prueba de concurrencia contra Postgres).
- La migración conserva los datos del Hito 8 y su downgrade está protegido.
- La prueba del invariante sigue pasando con cierres.

---

## Hito 10: Dashboard y estadísticas

**Objetivo:** ver tus finanzas en gráficos y tablas, en privado.

### Entregables
- **Capa de lectura (API)** en **FastAPI** (decisión del propietario, 2026-11-12), solo `GET` salvo
  el inicio y el cierre de sesión, que reutiliza `services/` (las mismas lecturas que
  `get_summary`, `get_bolsa_status`, `get_goal_progress`, `list_transactions`, `top_categories` y
  `list_pending_recurring`) sin duplicar reglas; los cálculos nuevos (ahorrado, disponible del mes,
  fecha estimada, alertas, evolución) en `domain/stats.py` (sección 13.3 del plan técnico).
- **Dashboard** en React + Vite + TypeScript + Tailwind + Recharts (`web/`), con el diseño de
  `docs/dashboard.md` (tokens, tipografía, puntos de corte, componentes, `copy.ts`, `format.ts`).
- **Componentes** de la sección 13.2 del plan técnico (`docs/plan-tecnico.md`) con el diseño de
  `docs/dashboard.md`: tarjetas, progreso por bolsa (original vs. ajustado), dona por categoría,
  evolución mensual, tabla con filtros, fijos pagados y pendientes, tarjeta por meta, alertas.
- **Acceso:** servicio `dashboard` de Compose (perfil `dashboard`) en `127.0.0.1` (túnel SSH) y,
  por decisión del propietario del 2026-11-12, también en `dash.puropockets.space` por el túnel de
  Cloudflare, **siempre detrás de Cloudflare Access** (solo el correo del propietario). El dashboard
  verifica el token de Access en cada petición que llega por Cloudflare (403 sin él) y luego pide la
  contraseña. El MCP no sirve rutas del dashboard.
- **Autenticación propia del dashboard:** la contraseña del propietario (argon2 del Hito 3), cookie
  firmada HttpOnly y SameSite=Strict de 12 h, límite de intentos; sin tablas nuevas.
- **Rol de solo lectura** (`scripts/create_dashboard_role.sql`) sin acceso a `oauth_*`; la API se
  niega a arrancar con un rol que puede escribir o leer `oauth_*`.
- **Cabeceras de seguridad y privacidad:** CSP, sin CORS, sin CDN ni analíticas, nada financiero en
  el almacenamiento del navegador ni en la URL (solo el mes).

### Prompt para /speckit-specify
> El propietario quiere consultar en una página web privada cuánto ingresó, cuánto gastó y cuánto le queda por bolsa, en qué categorías gasta más, cómo evolucionan sus meses y cómo van sus metas de ahorro. Los datos deben coincidir exactamente con los que le reporta Claude. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Los totales del dashboard coinciden con `get_summary` para el mismo mes, y bolsas, metas y
  movimientos con `get_bolsa_status`, `get_goal_progress` y `list_transactions` (prueba con las
  tools por MCP).
- Desde internet solo se llega al dashboard por `dash.puropockets.space` y pasando Cloudflare
  Access: sin un token de Access válido (vencido, de otra aplicación, de otro equipo o mal firmado),
  todo responde 403, incluso el inicio de sesión; `mcp.puropockets.space` no sirve `/` ni `/api`; el
  puerto solo se publica en `127.0.0.1`.
- Los movimientos anulados se distinguen y no suman.
- Los totales se muestran en colones.
- Sin sesión, todo `/api` responde 401; otro verbo, 405; la contraseña mala y el exceso de intentos
  se rechazan; la cookie es HttpOnly y SameSite=Strict.
- La API no arranca con un rol que puede escribir en tablas de negocio o leer `oauth_*`.
- "Ahorrado" y la evolución coinciden con un conjunto sintético calculado a mano.
- Los registros no tienen montos, notas, descripciones ni nombres de metas.
- Sin scroll horizontal de 320 a 1920 px, navegación con objetivos de 44 px y sin violaciones graves
  de accesibilidad en claro y oscuro (Playwright y axe, en el equipo de desarrollo).
- Las pruebas de los hitos anteriores siguen pasando.

---

## Hito 11: Operación y endurecimiento

**Objetivo:** que el sistema sea confiable a largo plazo, porque son tus finanzas.

### Entregables
- **Respaldos automáticos** de Postgres (`pg_dump`), con retención definida y copia fuera del homelab.
- **Restauración probada:** restaurar un respaldo en una base limpia y verificar el invariante.
- **Monitoreo básico:** healthchecks, alerta si el servicio cae, revisión de espacio en disco.
- **Actualizaciones:** procedimiento para actualizar imágenes de Docker y dependencias.
- **Revisión de seguridad:** secretos rotados, puertos expuestos, permisos, registros de acceso.
- **Revisión de uso de recursos** del homelab (memoria y disco) con todo corriendo.
- **Documentación final:** README completo y guía de recuperación ante desastres.

### Prompt para /speckit-specify
> El propietario quiere tener la seguridad de que sus datos financieros no se pierdan y de que el sistema se pueda recuperar. Necesita respaldos automáticos, una restauración comprobada, avisos si el servicio falla y un procedimiento claro para actualizar y recuperar el sistema. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Terminado cuando
- Se hizo una restauración real desde un respaldo y los saldos y el invariante coinciden.
- Si apagas el servicio, recibes un aviso.
- Existe una guía escrita para recuperar el sistema desde cero.

---

## Hito 12: Registro automático desde avisos bancarios

**Objetivo:** que los avisos por correo de BAC y BN se registren solos, sin duplicarse y sin que un
correo falso pueda crear un movimiento. Antes de empezar: el propietario aprueba la enmienda 2.0.0 de
la constitución (sección 18) y se confirma el orden respecto del Hito 11.

Alcance (RN-60): **BAC** (compra con tarjeta, SINPE debitada y SINPE acreditada) y **BN** (compra con
tarjeta). Las transferencias de BN llegan solo por SMS y siguen manuales; BCR y Banco Popular quedan
fuera.

### Entregables
- **Recepción:** dirección `avisos@puropockets.space` con Cloudflare Email Routing y un Email Worker que
  entrega el correo crudo, firmado con HMAC, al servicio `notices` (`avisos.puropockets.space`, detrás
  de Cloudflare Access), con reenvío a una bandeja de respaldo si el servicio falla. Pasos manuales
  del propietario: el filtro de Gmail por remitente en **cada** cuenta donde llega un banco, y la
  verificación de que la firma de BN también sobrevive al reenvío (la de BAC ya se comprobó el
  2026-12-09).
- **Verificación (RN-61):** remitente permitido, DKIM verificado por el servidor con dominio igual al
  del remitente, formato reconocido, llave única y datos válidos. Un correo no auténtico no se guarda.
- **Parsers** de cada plantilla (BAC compra, BAC SINPE, BN compra) como funciones puras, con montos en
  enteros, fechas de Costa Rica y sin abrir enlaces ni imágenes.
- **Duplicados (RN-62, 70, 71):** llave única y identificador de mensaje con índice único; posible
  duplicado contra un gasto manual; anular un movimiento automático no lo reabre.
- **Fuentes y bolsas (RN-65):** asignar cuentas IBAN y tarjetas a bolsas, reglas por comercio y
  "pendiente de clasificar".
- **Registro (RN-63, 64, 66, 67):** compras y débitos como gastos, créditos como extras pendientes,
  posible salario para el ritual de fin de mes, tipo de cambio del BCCR para USD, mes cerrado a
  "requiere atención".
- **Requiere atención (RN-69, 72, 73, 74):** estado, motivos, resolución por tool, alerta en
  `get_summary` y en el dashboard, y sin guardar el correo completo.
- **Migración** `0009_bank_notices` que conserva los datos del Hito 10 o 11, con downgrade protegido.
- **Tools:** `manage_bank_sources`, `manage_merchant_rules`, `manage_salary_rule`, `list_bank_notices`,
  `resolve_bank_notice`; `get_summary` agrega `pending_notices`.
- **Pruebas** con avisos **sintéticos** firmados en la prueba (no se suben correos reales) y el
  invariante 11.4.

### Prompt para /speckit-specify
> El propietario quiere que los avisos por correo de sus compras con tarjeta y transferencias SINPE de BAC, y de sus compras con tarjeta de BN, se registren solos como gastos o ingresos extra pendientes, sin tener que escribirlos. Un correo falso o repetido no debe crear ni duplicar un movimiento. Cada cuenta o tarjeta se asigna a una bolsa, y lo que no se pueda registrar solo debe quedar visible para que lo revise. Incluye pruebas automáticas que verifiquen los criterios de aceptación.

### Riesgos y mitigaciones
- Un correo falso crea gastos: verificación DKIM con dominio alineado, lista de remitentes y llave única.
- Un banco cambia el formato de su aviso: el aviso queda como "formato no reconocido", no se registra mal.
- La firma de BN no caduca y se podría reenviar un correo viejo: llave única y límite de antigüedad.
- El reenvío de Gmail altera un correo: se comprueba con avisos reales antes de construir.
- El servicio nuevo expone un endpoint público: HMAC, Cloudflare Access, rol de base de datos propio
  e interruptor `BANK_NOTICES_ENABLED`.

### Terminado cuando
- Un aviso real de BAC (compra y SINPE) y uno de BN (compra), reenviados por el filtro de Gmail,
  crean exactamente un movimiento cada uno, con la bolsa de su fuente.
- El mismo correo recibido dos veces, o dos correos con la misma llave, no duplican el movimiento.
- Un correo con remitente falso, con la firma de un tercero sin la del banco o con el cuerpo alterado
  no crea ningún movimiento ni se guarda.
- Un SINPE acreditado crea un extra pendiente ("sin asignar") y nunca se reparte solo; uno que cumple
  la regla de salario queda como "posible salario" y no crea ingreso.
- Un aviso de una fuente desconocida, de una bolsa archivada, de un mes cerrado, de un correo viejo,
  en dólares sin tipo de cambio o igual a un gasto manual queda en "requiere atención" sin crear nada.
- Anular un movimiento automático y recibir otra vez su aviso no lo vuelve a registrar.
- Un aviso en dólares se convierte con el tipo de cambio de venta del BCCR de su fecha.
- Resolver un aviso (registrar o descartar) funciona por tool, con vista previa y aprobación explícita.
- Los registros no tienen montos, comercios, conceptos, direcciones ni IBAN; no se guarda el correo
  completo.
- Dos avisos iguales simultáneos crean un solo movimiento (prueba de concurrencia contra Postgres).
- La migración conserva los datos del hito anterior y su downgrade está protegido.
- La prueba del invariante sigue pasando, y las pruebas de los hitos anteriores también.

---

## 4. Registro de cambios

| Versión | Fecha | Cambio |
|---|---|---|
| 0.1 | 2026-11-09 | Primera versión: 12 hitos (0 a 11), con acceso remoto y autenticación antes que cualquier dato real. |
| 0.2 | 2026-11-09 | Porcentajes iniciales con nombres explícitos (Necesidades 50 %, Ahorro 30 %, Gustos 20 %) en los Hitos 4 y 5. Verificación de memoria con `docker stats` en el Hito 1. Referencias a `CONSTITUCION.md` corregidas a `docs/origen/CONSTITUCION-origen.md` (archivado). La sección 13 se cita en el plan técnico; la sección 14 queda en la constitución. |
| 0.3 | 2026-11-09 | Las reglas sobre datos reales, capa de negocio, invariante y pruebas por hito pasan a la gobernanza de la constitución; la sección 1 conserva dos principios y enlaza a la gobernanza. Cada "Prompt para /speckit-specify" (Hitos 1 a 11) pide pruebas automáticas de forma explícita. |
| 0.4 | 2026-11-09 | El transporte Streamable HTTP pasa del Hito 2 al Hito 1 (clarificación de la spec `001-cimientos`); en el Hito 2 se expone por el túnel. |
| 0.5 | 2026-11-09 | Se quita el SDK de MCP de las decisiones pendientes (decidido: `mcp==2.3.0` con `MCPServer`). El "Terminado cuando" del Hito 1 precisa que en GitHub Actions corren ruff y las pruebas unitarias, y las de integración en el equipo de desarrollo. |
| 0.6 | 2026-11-09 | Se quita de la sección 3 la decisión del servidor de autorización de OAuth (decidido en el Hito 3: propio y mínimo, para un único usuario; registrado en `docs/plan-tecnico.md`). |
| 0.7 | 2026-11-10 | Hito 4: se agrega `preview_initial_balance` a sus tools (principio 3.2 de la constitución; registrado en `docs/plan-tecnico.md` v0.6). La prueba del invariante de integridad empieza en el Hito 4, el primero que registra dinero (regla no negociable 3 de la constitución, que prevalece); el Hito 5 la extiende. Los datos iniciales son solo las bolsas; el 50/30/20 lo guarda el propietario (decisión del 2026-11-10). |
| 0.8 | 2026-11-10 | Se quita de la sección 3 la decisión #12 (resuelta; constitución 1.0.1). Hito 5: tablas con nombres en inglés (`incomes`, `expenses`, `idempotency_keys`) y migración que conserva los datos del Hito 4; tools `preview_income` (principio 3.2), `create_category` y `list_categories`; anulación del saldo inicial; RN-59 pasa del Hito 8 al Hito 5 en la vista general (sus entregables ya la citaban) y se agregan RN-02, 03 y 08 por el reparto del salario; dos criterios más en "Terminado cuando" (USD sin tipo de cambio; migración y downgrade). |
| 0.9 | 2026-11-11 | Hito 6: entregables con la migración `0005_extras_recurring` (que conserva los datos del Hito 5), contexto con solo agregados, ficha de vista previa e instrucciones del servidor, gastos fijos con historial de monto y pago con `add_expense`, "sin asignar" en resumen y listado, invariante extendido. Se quita la cuestión de `/speckit-clarify` (decidida por el propietario: gastos fijos bajo demanda). Cuatro criterios más en "Terminado cuando" (aprobación explícita, pago de fijo en USD, migración y downgrade, invariante). |
| 0.10 | 2026-11-11 | Se quita de la sección 3 la decisión #11 (resuelta; constitución 1.0.3). Hito 7: entregables con la migración `0006_pockets_goals` (conserva los datos del Hito 6), reajuste que escribe el conjunto completo del mes, archivado que redistribuye el mes actual y los futuros, metas evaluadas en cada operación que sube un saldo, metas en el contexto del extra; reglas de la vista general y del entregable de metas ajustadas (RN-26 y 27 derogadas, RN-30 resuelta); cuatro criterios más en "Terminado cuando". Hito 8: pruebas pendientes del archivado de bolsas con saldo. |
| 0.11 | 2026-11-11 | Hito 8: RN-58 decidida (constitución 1.0.4); vista general sin RN-45 (derogada) y con RN-18 completada; entregables con la migración `0007_transfers` (conserva los datos del Hito 7), tabla inmutable en inglés, vista previa con ficha, bloqueo de las dos bolsas, presupuesto ajustado con una sola función, advertencia de sobregasto con los cálculos nuevos e invariante con transferencias; cuatro criterios más en "Terminado cuando" (concurrencia, inmutabilidad, aprobación explícita, migración y downgrade). |
| 0.12 | 2026-11-11 | Nuevo flujo de trabajo por hito desde el Hito 9 (sección 1): Claude escribe `spec.md`, un `plan.md` delgado con todo dentro y un `progreso.md`, hace una autorrevisión contra la constitución e implementa de una vez, sin los comandos de Spec Kit (decisión del propietario, 2026-11-11). Hito 9: RN-51 decidida (constitución 1.0.5); vista general con RN-44, 46 a 53, 58 y 6.5; entregables con la migración `0008_month_closures`, la regla única de mes cerrado para todas las tools, la alerta de cierre pendiente, el ritual en las instrucciones del servidor y el destino sugerido; seis criterios más en "Terminado cuando". Se quitan de los Hitos 5 y 8 las frases "todos los meses están abiertos". |
| 0.13 | 2026-11-12 | Se quita de la sección 3 la decisión del framework de la API del dashboard (resuelta por el propietario: FastAPI; registrada en `docs/plan-tecnico.md` v0.12). Hito 10: entregables con la referencia de diseño al archivo real (`docs/dashboard.md`), la capa de lectura que reutiliza `services/`, el servicio `dashboard` en red privada, la autenticación propia con la contraseña del Hito 3, el rol de solo lectura comprobado al arrancar, cabeceras y privacidad; vista general con las reglas que muestra; seis criterios más en "Terminado cuando". |
| 0.14 | 2026-11-12 | Hito 10: el propietario decide publicar el dashboard por el túnel de Cloudflare en `dash.puropockets.space`, siempre detrás de Cloudflare Access y de su contraseña (antes: solo red privada). Entregable de acceso y criterio "no accesible desde internet" ajustados: sin token de Access válido, 403. |
| 0.15 | 2026-12-09 | Nuevo Hito 12, registro automático desde avisos bancarios de BAC y BN (enmienda 2.0.0 de la constitución, sección 18, RN-60 a RN-74; plan técnico v0.14): vista general, nota en la sección 3 sobre su orden (por confirmar, sin renumerar el Hito 11), entregables, prompt, riesgos y 12 criterios de "Terminado cuando". Las transferencias de BN, BCR y Banco Popular quedan fuera. |
| 0.16 | 2026-12-18 | Hito 10: el dashboard se puede instalar en el celular (Android e iOS) como app web (PWA), por decisión del propietario; detalle en `docs/plan-tecnico.md` v0.16. No cambia el alcance de otros hitos. |
| 0.17 | 2026-12-18 | Notificaciones al celular (Web Push), por decisión del propietario: spec en `specs/013-notificaciones/` y `docs/plan-tecnico.md` v0.17. Trabajo fuera de la numeración de hitos (no renumera el Hito 11). |
