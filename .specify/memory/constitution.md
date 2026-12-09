# Constitución de Puro Pockets

**Versión:** 2.0.0
**Ratificada:** 2026-11-09
**Propietario:** Oscar Zúñiga ("TosTar")

Esta constitución contiene las reglas de negocio (`RN-xx`), los principios, el registro de
decisiones y la gobernanza del proyecto. Está derivada del documento de origen v0.3
(`docs/origen/CONSTITUCION-origen.md`, archivado).

La numeración de las secciones conserva la del documento de origen. Las secciones 12, 13, 15, 16
y 17 (integración MCP, dashboard, requerimientos no funcionales, arquitectura y esquema de datos)
están en `docs/plan-tecnico.md`. La sección 18 (registro automático desde avisos bancarios) es nueva
en la versión 2.0.0 y no existe en el documento de origen.

---

## 1. Visión

Una aplicación **personal** para llevar el control del dinero: cuánto entra, a dónde se va y cuánto se ahorra. El ingreso neto de cada mes se reparte en **bolsas** con porcentajes editables (idea base: 50 % necesidades, 30 % ahorro, 20 % gustos). El registro y las consultas se hacen conversando con Claude; los movimientos de BAC y BN pueden registrarse solos a partir de los avisos por correo del banco (sección 18). Un dashboard muestra las estadísticas.

**Objetivos:**
1. Saber en qué se gasta más.
2. Saber qué gastos son necesarios y cuáles son fijos mensuales.
3. Saber cuánto ingresa por mes.
4. Repartir el ingreso por porcentajes modificables.
5. Ver cuánto del presupuesto de cada bolsa se ha gastado y cuánto se ha ingresado al ahorro.
6. Servir como **proyecto de aprendizaje** (MCP, diseño de datos, IA integrada).

---

## 2. Alcance

### 2.1 Dentro del alcance **[DECIDIDO]**
- Registro manual de ingresos y gastos, en **colones (CRC) y dólares (USD)**.
- Carga de un saldo inicial al comenzar.
- Bolsas de dinero configurables, con porcentajes por mes.
- Gastos fijos mensuales.
- Metas de ahorro asociadas a bolsas acumulables.
- Movimientos de dinero entre bolsas.
- Anulación con registro de ingresos y gastos mal registrados.
- Cierre de mes.
- Estadísticas y dashboard interactivo.
- Integración con Claude mediante un servidor MCP.
- Registro automático de movimientos a partir de los avisos por correo de BAC y BN (sección 18).

### 2.2 Fuera del alcance (por ahora) **[DECIDIDO]**
- **Conexión con cuentas bancarias o tarjetas por API, y conciliación contra el saldo real del banco.** La única entrada automática son los avisos por correo de BAC y BN (sección 18). Todo lo demás es manual: otros bancos, las transferencias de BN (llegan solo por SMS) y cualquier tipo de aviso no listado en RN-60.
- Producción, multiusuario o venta. Es un proyecto personal.
- Asesoría financiera. Las recomendaciones de Claude son heurísticas de presupuesto, no asesoría profesional.
- Monedas distintas de colones y dólares.

### 2.3 Consecuencia importante
Como no hay conciliación con el banco, la app mide **flujos registrados**, no el saldo real de las cuentas. Si se olvida registrar un gasto, o llega un movimiento que ningún aviso cubre (por ejemplo, una transferencia de BN), la app y el dinero real se separan. Los avisos automáticos reducen esos olvidos, pero no los eliminan. Un "ajuste de saldo" manual queda como idea futura, no como requerimiento actual.

---

## 3. Principios de diseño

1. **La app calcula y valida; Claude interpreta y recomienda; el usuario decide.** La app nunca opina. Claude nunca guarda una decisión financiera sin confirmación. **Excepción (sección 18):** un movimiento que llega en un aviso bancario verificado se registra sin confirmación, porque es un hecho ya ocurrido en el banco y no una decisión; repartir dinero, moverlo entre bolsas y cerrar un mes siguen exigiendo la aprobación del propietario.
2. **Previsualizar antes de confirmar.** Toda operación que reparte o mueve dinero tiene una tool de vista previa (`preview_*`) que no guarda nada, y otra que ejecuta. El registro automático de avisos (sección 18) cumple este principio porque nunca reparte ni mueve dinero: un gasto solo resta de su bolsa y un ingreso queda pendiente de reparto.
3. **Calcular, no guardar números sueltos.** Saldos, avances de metas y sobrantes se derivan del historial de movimientos. No existe un campo "saldo" que se edite a mano.
4. **Libro mayor inmutable.** Los movimientos no se editan ni se borran. Un error se corrige con un movimiento contrario, una anulación registrada o un ajuste.
5. **El dinero es entero.** Los cálculos usan colones enteros. Los dólares se guardan en centavos enteros. Nunca `float`.
6. **Operaciones atómicas.** Si una operación implica varios cambios (crear bolsa + reajustar porcentajes, cerrar mes + registrar transferencias), se guarda todo o nada.
7. **Registrar la realidad antes que imponer reglas.** Un gasto que deja una bolsa en negativo **no se bloquea**: se registra, se avisa y se propone cómo cubrirlo.
8. **Archivar, no borrar.** Lo que tiene historial (bolsas, metas, categorías) se marca inactivo.
9. **Historial por mes.** Los porcentajes se guardan por mes para que un cambio actual no altere estadísticas pasadas.
10. Los datos se almacenan en el servidor del propietario. Al usar Claude mediante MCP, la información consultada y registrada transita por Cloudflare y Anthropic, y el propietario acepta ese tránsito. Los avisos bancarios transitan además por el Gmail del propietario y por Cloudflare Email Routing, y el propietario también acepta ese tránsito. Las tools devuelven solo la información necesaria para cada consulta (minimización).
11. **Lo que llega de afuera no es confiable hasta que se verifica.** Un aviso bancario solo se registra si su firma DKIM y su remitente comprueban que lo envió el banco (RN-61); el texto libre que escribe un tercero nunca decide nada (RN-68).

---

## 4. Glosario

| Término | Definición |
|---|---|
| **Bolsa** | Contenedor de dinero con un propósito (Necesidades, Gustos, Ahorro, Emergencia…). Se pueden crear nuevas en cualquier momento. |
| **Comportamiento** | Cómo se comporta una bolsa: `consumo` o `acumulable` (ver sección 6). |
| **Mes presupuestario** | Mes al que pertenece un presupuesto, formato `YYYY-MM`. El salario que entra a fin de mes financia el mes siguiente. |
| **Ingreso base** | El salario mensual. Se reparte con los porcentajes del mes. |
| **Ingreso extra** | Cualquier otro ingreso. No tiene regla fija: cada vez se decide el reparto. |
| **Saldo inicial** | Dinero con el que se arranca la app, cargado una sola vez y repartido por montos entre las bolsas. |
| **Presupuesto original** | Lo que sale de aplicar los porcentajes al ingreso. |
| **Presupuesto ajustado** | Original más transferencias recibidas menos enviadas. |
| **Meta** | Objetivo de ahorro (con monto) asociado a una bolsa acumulable. **No tiene dinero propio:** su dinero es el de la bolsa. |
| **Transferencia** | Movimiento registrado de dinero entre bolsas. |
| **Anulación** | Marca registrada (con fecha y motivo) que deja sin efecto un ingreso o gasto mal registrado, sin borrarlo. |
| **Moneda base** | Colones (CRC). Todos los cálculos se hacen en colones. |
| **Tipo de cambio** | Colones por dólar, usado al convertir un movimiento en USD. Se guarda en cada movimiento. |
| **Cierre de mes** | Proceso donde se resuelven déficits y se decide el destino de los sobrantes. |
| **MCP** | Model Context Protocol: estándar para darle herramientas (tools) a Claude. |
| **Aviso bancario** | Correo automático de BAC o BN que informa de un movimiento (sección 18). |
| **Fuente bancaria** | Cuenta IBAN o tarjeta (por sus últimos 4 dígitos) asignada a una bolsa, para saber a qué bolsa corresponde un aviso. |
| **Requiere atención** | Estado de un aviso auténtico que no se pudo registrar solo (RN-69). |

---

## 5. Ingresos, monedas y saldo inicial

### 5.1 Ingreso base (salario) **[DECIDIDO]**
- El salario **ingresa a fin de cada mes** y se toma como el ingreso neto del **mes siguiente**.
- Ejemplo: el salario que entra el 30 de noviembre pertenece al mes presupuestario 2026-12 y se reparte con los porcentajes de diciembre.
- Los gastos pertenecen al mes calendario en que ocurren (el mes se deriva de la fecha del gasto).

### 5.2 Porcentajes por mes **[DECIDIDO]**
- Los porcentajes son **modificables**.
- **RN-01:** los porcentajes de un mes deben **sumar exactamente 100**. La app rechaza cualquier configuración que no cumpla.
- **RN-02:** los porcentajes se guardan **por mes** (los porcentajes de cada mes). Cambiar los porcentajes no altera meses anteriores.
- **RN-03 [PROPUESTO]:** si un mes no tiene porcentajes definidos, se copian del mes anterior.
- Configuración inicial sugerida: Necesidades 50 %, Ahorro 30 %, Gustos 20 %.

### 5.3 Ingreso extra **[DECIDIDO]**
- **RN-04:** el ingreso extra **no tiene regla fija de porcentajes**. Cada vez que entra, se pregunta cómo repartirlo.
- **RN-05:** **Claude recomienda las bolsas y los porcentajes**, basándose en el contexto del mes (qué bolsa va corta, gastos fijos pendientes, metas, repartos anteriores). El usuario confirma o ajusta.
- **RN-06:** un extra recién registrado queda en estado `pendiente` y se muestra como "sin asignar" en el dashboard hasta que se confirme el reparto. Nunca se asigna a ciegas.
- **RN-07:** el reparto del extra puede incluir **bolsas personalizadas** (por ejemplo, Emergencia).
- **RN-08:** el reparto en montos se calcula con enteros: las primeras bolsas reciben el monto redondeado y **la última absorbe el residuo** (por resta), para que la suma sea exacta.
- **RN-09 [DECIDIDO]:** el extra pertenece al **mes en que entra** (el mes presupuestario = mes de su fecha).

Flujo:

```
Usuario: "Me entraron 40.000 extra"
  → register_extra_income        (queda pendiente)
  → get_allocation_context       (datos del mes)
  → Claude propone bolsas y %    (con explicación breve)
  → Usuario confirma o ajusta
  → confirm_allocation           (valida suma = 100, guarda)
```

### 5.4 Monedas: colones y dólares
- **RN-55 [DECIDIDO]:** la app soporta **colones (CRC) y dólares (USD)** en ingresos, gastos y gastos fijos.
- **RN-56 [DECIDIDO]:** la **moneda base es el colón**. Todos los cálculos (presupuestos, saldos, porcentajes, estadísticas) se hacen en colones enteros. Un movimiento en dólares se convierte a colones al registrarlo.
- **RN-57 [DECIDIDO]:** cada movimiento en USD guarda **su moneda original, su monto original (en centavos) y el tipo de cambio usado**. El equivalente en colones se calcula una vez y **no se recalcula** después, para que el historial no cambie cuando cambia el dólar.
- Conversión (tipo de cambio guardado como entero: colones por dólar × 100):

```
monto_crc = redondeo( monto_usd_centavos × tipo_cambio / 10 000 )     (redondeo half-up)

Ejemplo: USD 10,00 a ₡512,34  →  1 000 × 51 234 / 10 000 = 5 123,4  →  ₡5 123
```

- En el dashboard, los totales se muestran en colones. Mostrar un equivalente en dólares es opcional.
- Los detalles de esta política (fuente del tipo de cambio, ahorros que se quieran conservar en dólares) están en la decisión #12, resuelta el 2026-11-10. Excepción: en un aviso bancario automático en dólares el tipo de cambio lo pone el BCCR, no el propietario (RN-67).

### 5.5 Saldo inicial **[DECIDIDO]**
- **RN-54:** la app **arranca con una carga de saldo inicial**: el dinero que ya existe al comenzar, repartido por **montos explícitos** entre las bolsas (no por porcentajes). Claude puede ayudar a proponer el reparto.
- El saldo inicial es un registro especial (de tipo saldo inicial). **No cuenta como ingreso del mes** en las estadísticas de ingresos, pero sí forma parte de los saldos de las bolsas.
- Se carga una sola vez, al inicio, con la tool `load_initial_balance`.

---

## 6. Bolsas

### 6.1 Definición **[DECIDIDO]**
- Las bolsas **no son fijas**: se pueden agregar en cualquier momento.
- Una bolsa puede ser un **tipo propio** (por ejemplo, Emergencia es su propia bolsa, no un subtipo de Ahorro).
- **RN-10:** cada bolsa tiene un `comportamiento` que define cómo funciona. No existe una lista fija de "tipos" en el código.
- El grupo, opcional, solo sirve para estadísticas agrupadas (por ejemplo, agrupar Ahorro, Emergencia y Viaje). Puede quedar vacío.

### 6.2 Comportamientos **[DECIDIDO]**

| Comportamiento | Se usa para | Al empezar el mes | Al cerrar el mes | Metas |
|---|---|---|---|---|
| `consumo` | Registrar **gastos** (Necesidades, Gustos) | Empieza en **cero** | El sobrante se envía al destino que el usuario decida | No |
| `acumulable` | **Guardar** dinero (Ahorro, Emergencia, Viaje) | Conserva su saldo | No se modifica | **Sí** |

- **RN-11:** una bolsa `consumo` **no arrastra** su saldo al mes siguiente. Su sobrante se resuelve en el cierre de mes (sección 10).
- **RN-12:** una bolsa `acumulable` **siempre conserva su saldo**.
- Bolsas iniciales sugeridas: Necesidades (`consumo`), Gustos (`consumo`), Ahorro (`acumulable`).

### 6.3 Crear una bolsa **[DECIDIDO]**
- **RN-13:** al crear una bolsa **se reajustan los porcentajes de reparto** en la misma operación atómica. Debe quedar la suma en 100 %.
- Estrategias de reajuste que Claude puede ofrecer:

| Estrategia | Cómo funciona |
|---|---|
| Proporcional | Todas las bolsas existentes bajan en la misma proporción. |
| Desde una bolsa | Solo una bolsa cede el porcentaje. |
| Manual | El usuario indica el reparto completo. |

- **RN-14:** el reajuste proporcional usa enteros, y **la última bolsa absorbe el residuo**.
- **RN-15 [DECIDIDO]:** una bolsa nueva aplica desde el **mes siguiente** por defecto. Se puede pedir expresamente que aplique de inmediato, lo que obliga a recalcular el mes en curso.
- Flujo: `preview_rebalance` (sin guardar) → confirmación → `create_bolsa`.

### 6.4 Archivar una bolsa
- **RN-16:** una bolsa con movimientos **nunca se borra**: se archiva (queda inactiva).
- **RN-17:** al archivar, su porcentaje debe redistribuirse para que la suma siga en 100.
- **RN-18 [DECIDIDO]:** para archivar una bolsa con saldo, **se exige moverlo a otra bolsa** mediante una transferencia registrada (motivo `reasignacion`). Una bolsa solo puede archivarse cuando su saldo (o disponible, si es de consumo) es cero.
- Si la bolsa tiene una meta activa, la meta se archiva junto con la bolsa.

### 6.5 Destino de sobrante por defecto **[PROPUESTO]**
Cada bolsa `consumo` puede tener un destino de sobrante sugerido (por ejemplo, el sobrante de Gustos va a Viaje). Claude parte de ahí al proponer el cierre y el usuario solo confirma. El destino siempre es una bolsa acumulable.

---

## 7. Metas de ahorro **[DECIDIDO]**

**Principio central:** una meta **no tiene dinero propio**. Es un objetivo asociado a una bolsa acumulable, y su dinero **es el mismo dinero de la bolsa**. El dinero que se gasta de la bolsa se gasta de la bolsa, y el avance de la meta se calcula a partir del saldo de esa bolsa.

- **RN-19:** una meta tiene **nombre y monto objetivo** (en colones). Ejemplo: viaje de ₡500.000.
- **RN-20:** la **fecha objetivo es opcional**. No hay fecha obligatoria de cumplimiento.
- **RN-21:** una meta se asocia a **una bolsa acumulable**. La app rechaza asociarla a una bolsa de consumo (validación en la tool `create_goal`).
- **RN-22 [DECIDIDO]:** una bolsa tiene **como máximo una meta activa a la vez**. Si se quiere una segunda meta, se crea otra bolsa acumulable para ella. Razón: con dinero compartido, dos metas en la misma bolsa harían ambiguo el avance de cada una. (Decisión #11, resuelta el 2026-11-11.)
- **RN-23:** el **avance de una meta se calcula** a partir del saldo de su bolsa. No existen aportes ni retiros propios de la meta.
- **RN-24:** estados de una meta: `activa`, `lograda`, `pausada`.
  - **[PROPUESTO]** Pasa automáticamente a `lograda` cuando el saldo de la bolsa alcanza el monto objetivo, y se registra la fecha del logro. **Permanece `lograda` aunque el saldo baje después** (gastar el dinero del viaje no "deshace" la meta).
- **RN-25:** el dinero llega a la bolsa por las vías normales (asignaciones por porcentaje, extras, transferencias, sobrantes de cierre, saldo inicial) y sale por gastos y transferencias. La meta no agrega ningún tipo de movimiento nuevo.
- **RN-26 [DEROGADA en v0.2]:** *(antes: solo se podía mover el saldo libre; el dinero de metas estaba protegido.)* Ya no existe "saldo libre" separado: todo el saldo de la bolsa es el mismo dinero de la meta.
- **RN-27 [DEROGADA en v0.2]:** *(antes: los aportes a una meta requerían saldo libre.)* Ya no hay aportes propios de la meta.
- **RN-28 [PROPUESTO]:** Claude puede proyectar una **fecha estimada** de cumplimiento usando el promedio mensual de la **variación neta del saldo** de la bolsa. Si ese promedio es cero o negativo, no hay estimación. (La app entrega los números; Claude hace la proyección.)
- **RN-29 [PROPUESTO]:** si el saldo supera el monto objetivo, el excedente **permanece en la bolsa**. Claude puede sugerir qué hacer con él (mover a otra bolsa, crear una meta nueva), siempre con confirmación.
- **RN-30 [RESUELTA]:** gastar el dinero de una meta es **un gasto normal contra su bolsa**. No hay una operación especial.

```
Bolsa "Viaje" (acumulable)            Meta: ₡500.000
 saldo ₡180.000   →   avance 36 %   →   faltan ₡320.000
 (gasto de ₡30.000 en la bolsa → saldo ₡150.000 → avance 30 %)
```

---

## 8. Gastos

- **RN-31:** un gasto tiene monto positivo, fecha, moneda, bolsa, categoría (opcional) y descripción.
- **RN-32:** el gasto pertenece al **mes calendario** de su fecha.
- **RN-33 [DECIDIDO]:** los gastos pueden registrarse contra **cualquier bolsa**, incluidas las acumulables. Gastar de una bolsa acumulable reduce su saldo (y, por tanto, el avance de su meta, si la tiene).
- **RN-34 [PROPUESTO]:** un gasto sin categoría clara queda como "pendiente de clasificar" y no se pierde.
- **Categorías:** lista editable, cada una asociada a una bolsa por defecto.

### 8.1 Gastos fijos mensuales **[DECIDIDO]**
- Se registran plantillas (alquiler, internet, suscripciones) con monto, moneda y día del mes.
- **RN-35:** la app recuerda o genera el gasto cada mes, y muestra cuáles ya se pagaron y cuáles faltan.
- **RN-36:** los fijos pendientes alimentan el contexto que Claude usa para recomendar repartos.

### 8.2 Sobregasto **[DECIDIDO]**
- **RN-37:** un gasto que deja una bolsa en negativo **no se bloquea**. Se registra, la tool devuelve una advertencia con las bolsas que tienen saldo disponible, y Claude propone de dónde cubrirlo.
- **RN-38:** si no se cubre en el momento, la bolsa queda en negativo y el dashboard la marca en rojo hasta el cierre.

### 8.3 Correcciones: anulación con registro **[DECIDIDO]**
- **RN-53:** un ingreso o gasto mal registrado **no se borra ni se edita**: se **anula con registro** (fecha de anulación y motivo). Corregir un dato es anular el movimiento y registrar uno nuevo.
  - Solo se puede anular mientras el **mes esté abierto**. En un mes cerrado no se permite (ver RN-48).
  - Todos los cálculos y estadísticas **ignoran los movimientos anulados**, pero estos siguen visibles en el historial.
- **RN-59 [PROPUESTO]:** si se anula un ingreso ya repartido, sus asignaciones a las bolsas se revierten. Eso puede dejar una bolsa en negativo, y se aplica entonces la advertencia de RN-37.

---

## 9. Transferencias entre bolsas **[DECIDIDO]**

Principio: **el dinero es uno solo**. Si una bolsa se pasó, ese dinero salió de otra, y debe quedar registrado.

- **RN-39:** se puede mover dinero entre bolsas **en cualquier momento**, no solo al cierre.
- **RN-40:** todo movimiento se guarda en el registro de transferencias con fecha, mes, origen, destino, monto (en colones), motivo y nota.
- **RN-41:** el monto debe ser positivo y el origen distinto del destino.
- **RN-42:** no se puede mover más de lo disponible en la bolsa de origen (su saldo, si es acumulable; su disponible del mes, si es de consumo).
- **RN-43:** las transferencias **nunca se editan ni se borran**. Un error se corrige con una transferencia en sentido contrario.
- **RN-44:** un mes cerrado no admite transferencias nuevas.
- **RN-45 [DEROGADA en v0.2]:** *(antes: una transferencia podía tener como destino una meta.)* Las metas no reciben dinero: se transfiere a su bolsa.
- **RN-58 [DECIDIDO]:** al mover dinero **fuera de una bolsa que tiene una meta activa**, la tool de vista previa advierte el efecto sobre el avance de la meta (por ejemplo, "baja de 36 % a 30 %"). (Decidida el 2026-11-11, Hito 8.)
- Motivos permitidos: `cubrir_sobregasto`, `reasignacion`, `cierre_de_mes`, `ajuste`.
- El motivo de cada transferencia permite analizar patrones (por ejemplo, cuántas veces se cubrió Gustos con Necesidades, lo que indica si los porcentajes están mal calibrados).

### 9.1 Presupuesto ajustado
```
presupuesto ajustado = asignado + transferencias recibidas − transferencias enviadas
disponible           = presupuesto ajustado − gastado
```
El dashboard muestra **ambos** presupuestos (original y ajustado) para ver cuánto se desvió el plan.

Flujo: `preview_transfer` (sin guardar) → confirmación → `transfer_between_bolsas`.

---

## 10. Cierre de mes **[DECIDIDO]**

Las bolsas de consumo empiezan cada mes en cero, así que el sobrante o déficit se resuelve en un cierre.

### 10.1 Orden del cierre
1. **Resolver déficits:** las bolsas en negativo se cubren con transferencias desde otras bolsas.
   - Primero se usan los **sobrantes de bolsas de consumo**.
   - Si no alcanzan, **puede usarse el saldo de una bolsa acumulable** (RN-52), siempre con confirmación explícita.
2. **Distribuir sobrantes:** lo que queda se envía a destinos que el usuario elige.

### 10.2 Destinos posibles de un sobrante
1. Una **bolsa acumulable** (suma a su saldo y, por tanto, al avance de su meta si la tiene).
2. **Sobrante no destinado:** se registra explícitamente y no se arrastra al mes siguiente.

### 10.3 Reglas
- **RN-46:** `close_month` es **atómico**: se registran todas las transferencias y se marca el mes como cerrado, o no pasa nada.
- **RN-47:** la suma de destinos de una bolsa no puede superar su sobrante.
- **RN-48:** un mes cerrado **no se edita**. Las correcciones se hacen con un ajuste explícito y registrado.
- **RN-49:** si el mes no se cierra, queda `abierto` y el dashboard muestra una alerta de **cierre pendiente**.
- **RN-50:** si un déficit no se puede cubrir, se registra como **sobregasto no cubierto** y el mes se cierra igual. Aparece en las estadísticas.
- **RN-51 [DECIDIDO]:** el cierre del mes que termina ocurre junto con el reparto del nuevo salario, en un único ritual de fin de mes: (1) cerrar el mes, (2) registrar el salario, (3) repartir el mes nuevo con los porcentajes. (Decidida el 2026-11-11, Hito 9.)
- **RN-52 [DECIDIDO]:** un déficit **puede cubrirse con el saldo de una bolsa acumulable** cuando no hay sobrantes suficientes en bolsas de consumo. Requiere confirmación explícita, y la vista previa advierte el efecto sobre la meta de esa bolsa (RN-58).

### 10.4 Flujo
```
preview_month_close
  ├─ 1) Déficits
  ├─ 2) Sobrantes de consumo
  ├─ 3) Saldos acumulables disponibles para cubrir (con aviso de metas)
  └─ Propuesta de Claude (cubrir déficits, enviar sobrantes)
Usuario confirma o cambia
close_month
```

### 10.5 Alternativas descartadas
| Alternativa | Estado | Motivo |
|---|---|---|
| Arrastrar el sobrante de las bolsas de consumo al mes siguiente | **Descartada por el propietario** | Se prefiere reinicio en cero con destino explícito del sobrante. |
| Descontar el sobregasto del presupuesto del mes siguiente | No elegida | Se eligió cubrirlo moviendo dinero desde otras bolsas, con registro. |
| "Solo registrar" el sobregasto sin consecuencias | Solo como último recurso | Queda como "sobregasto no cubierto" (RN-50). |
| Metas con dinero propio (aportes y retiros separados de la bolsa) | **Descartada por el propietario** | La meta es un objetivo sobre el dinero de la bolsa, no un contenedor aparte (sección 7). |

---

## 11. Cálculos oficiales

Todos los valores de cálculo son colones enteros. `mes` tiene formato `YYYY-MM`. Los movimientos anulados se ignoran en todos los cálculos.

### 11.1 Bolsa de consumo (mes actual)
```
asignado             = Σ lo asignado a la bolsa por los ingresos del mes (mes presupuestario)
presupuesto ajustado = asignado + transferencias recibidas del mes − transferencias enviadas del mes
disponible           = presupuesto ajustado − gastos del mes
% usado              = gastos del mes / presupuesto ajustado   [PROPUESTO]
```
Se muestra también el % sobre el presupuesto original como dato de comportamiento.

### 11.2 Bolsa acumulable
```
saldo = Σ asignado (histórico, incluye saldo inicial)
      + Σ transferencias recibidas − Σ transferencias enviadas
      − Σ gastos
```

### 11.3 Meta
```
avance  = saldo de la bolsa asociada
falta   = max(0, monto_objetivo − avance)
% meta  = avance / monto_objetivo        (se muestra con tope de 100 %)
```

### 11.4 Invariante de integridad (debe tener test automático)
Los movimientos no crean ni destruyen dinero. En todo momento debe cumplirse:

```
Σ ingresos repartidos (incluye saldo inicial) − Σ gastos
   = Σ saldos de bolsas acumulables
   + Σ disponibles de bolsas de consumo de meses abiertos
   + Σ ajustes de cierre (sobrante no destinado suma; sobregasto no cubierto resta)
```

Los ingresos pendientes de repartir quedan fuera de la igualdad y se muestran aparte como "sin asignar".

---

## 14. Decisiones

### 14.1 Resueltas el 2026-11-09

| # | Tema | Decisión |
|---|---|---|
| 1 | Moneda | Se soportan **colones y dólares** (RN-55). Detalles de implementación en #12. |
| 2 | Cubrir déficit | **Sí**: puede cubrirse con el saldo de una bolsa acumulable, con confirmación explícita (RN-52). |
| 3 | Bolsa archivada | Se **exige mover su saldo a otra bolsa** antes de archivarla (RN-18). |
| 4 | Gasto desde meta | La meta **no tiene dinero propio**: es el mismo dinero de la bolsa acumulable. El gasto sale de la bolsa y el avance de la meta se calcula a partir de su saldo (sección 7, RN-30). |
| 5 | Creación de bolsa | **Mes siguiente por defecto** (RN-15). |
| 6 | Mes de un extra | **El mes en que entra** (RN-09). |
| 7 | Correcciones | **Anulación con registro, solo en mes abierto** (RN-53). |
| 8 | Primer mes | **Empezar con carga de saldo inicial** (RN-54). |
| 9 | Despliegue del MCP | **Resuelta en lo principal:** MCP remoto por HTTPS con túnel de Cloudflare, para usarlo desde claude.ai y el celular. **Pendiente:** el servidor de autorización de OAuth se decide en el Hito 3 (ver `HITOS.md`). |
| 10 | Stack | **Python** para el MCP. |

### 14.1.1 Resueltas el 2026-11-10

| # | Tema | Decisión |
|---|---|---|
| 12 | Monedas, detalles | (a) El tipo de cambio lo indica el propietario en cada movimiento en USD; si falta, la tool devuelve error y **nunca lo asume**. (b) Todo se convierte a colones al registrar (RN-56). (c) Las metas son solo en colones. (d) **Resuelta el 2026-11-10 (Hito 6):** un pago de un gasto fijo en USD exige el tipo de cambio que indique el propietario en ese pago; si falta, la tool devuelve error y **nunca lo asume ni reutiliza en silencio** el último usado. |

### 14.1.2 Resueltas el 2026-11-11

| # | Tema | Decisión |
|---|---|---|
| 11 | Metas por bolsa | **Una sola meta activa por bolsa** (RN-22). Para otra meta, se crea otra bolsa acumulable: evita el avance ambiguo al compartir el mismo dinero. |

### 14.1.3 Resueltas el 2026-11-14 y el 2026-12-09 (enmienda 2.0.0)

| # | Tema | Decisión |
|---|---|---|
| 13 | Registro desde avisos bancarios | Los avisos por correo de BAC y BN se registran **sin confirmación del propietario** si pasan la verificación de RN-61 (2026-11-14). Es una excepción al principio 3.1 y a 2.2. |
| 14 | Dólares en avisos | En un aviso automático en USD, el tipo de cambio es el de **venta del BCCR** de la fecha del comprobante (2026-11-14). **Modifica la decisión #12 (a)** solo para avisos automáticos; en un registro manual el tipo de cambio sigue indicándolo el propietario y nunca se asume. |
| 15 | Alcance de los avisos | Solo **BAC** (compra, SINPE debitada, SINPE acreditada) y **BN** (compra con tarjeta). Las transferencias de BN quedan manuales porque solo llegan por SMS, que no tiene firma verificable (2026-12-09). |
| 16 | Bolsa de un aviso | Cada **cuenta IBAN o tarjeta** se asigna a una bolsa (2026-12-09); además, reglas por comercio y "pendiente de clasificar" (RN-65). |

### 14.2 Abiertas y aplazadas

No hay decisiones [ABIERTO] ni [APLAZADO]. Quedan por confirmar por el propietario, al aprobar la
enmienda 2.0.0 o en la spec del Hito 12, los puntos [PROPUESTO] de la sección 18 (criterio de posible
duplicado, regla de salario, antigüedad máxima de 7 días, reglas por comercio y no guardar el correo
completo) y el orden del Hito 12 respecto del Hito 11 (`HITOS.md`).

---

## 18. Registro automático desde avisos bancarios **[PROPUESTO]**

Nueva en la versión 2.0.0. BAC y BN mandan por correo un aviso de cada movimiento; esta sección
permite que la app lo registre sola, sin que el propietario lo escriba. Lo que el propietario ya
decidió está marcado [DECIDIDO]; los detalles que se asumen para poder construirlo, [PROPUESTO] hasta
que los confirme. No hay conexión por API con ningún banco: solo se leen correos.

### 18.1 Alcance
- **RN-60 [DECIDIDO]:** solo se leen estos avisos. De **BAC**: compra con tarjeta, transferencia SINPE
  debitada y transferencia SINPE acreditada. De **BN**: compra con tarjeta. Todo lo demás (BCR, Banco
  Popular, las transferencias de BN, que solo llegan por SMS, retiros y cualquier otro aviso) sigue
  siendo manual. Agregar un banco o un tipo de aviso es una enmienda MINOR de esta sección.

### 18.2 Verificación y duplicados
- **RN-61 [DECIDIDO]:** un aviso se registra solo si cumple **todo** lo siguiente; si falla algo, no se
  registra solo:
  1. viene de una dirección permitida de ese banco;
  2. tiene una firma DKIM válida cuyo dominio es el del remitente, verificada por el propio servidor
     sobre el correo completo (nunca se confía en lo que digan Gmail o Cloudflare);
  3. su formato lo reconoce exactamente una plantilla de ese banco;
  4. su llave única (RN-62) no se ha visto;
  5. sus datos son válidos: monto entero positivo, fecha real y no futura, moneda CRC o USD.
- **RN-62 [DECIDIDO]:** cada aviso tiene una llave única, y un aviso con una llave ya vista no crea otro
  movimiento. La llave es: para una transferencia SINPE, banco + tipo + número de referencia; para una
  compra, banco + últimos 4 de la tarjeta + número de autorización + fecha + monto (y la referencia, si
  viene). Además se rechaza un correo con el mismo identificador de mensaje. Esto vale aunque el aviso
  llegue dos veces, por dos caminos o meses después (la firma de BN no caduca).

### 18.3 Qué se registra
- **RN-63 [DECIDIDO]:** un aviso que cumple RN-61 se registra **sin pedir confirmación**. Una compra o
  una transferencia debitada es un **gasto**; una transferencia acreditada es un **ingreso extra
  pendiente** ("sin asignar", RN-04 a 06). El registro automático **nunca reparte dinero, mueve dinero
  entre bolsas ni cierra un mes**: eso sigue exigiendo la aprobación del propietario.
- **RN-64 [DECIDIDO]:** la fecha del movimiento es la del comprobante, no la de recepción del correo
  (BN avisa con retraso). El gasto pertenece al mes calendario de esa fecha (RN-32) y el extra, a ese
  mismo mes (RN-09). Si ese mes está cerrado (RN-44, RN-48), el aviso no se registra y pasa a
  "requiere atención".
- **RN-65:** la **bolsa** sale de la fuente del aviso. **[DECIDIDO]** cada cuenta IBAN o tarjeta
  (identificada por sus últimos 4 dígitos) se asigna a una bolsa, y una fuente no puede estar asignada
  a dos. **[PROPUESTO]** el propietario puede definir reglas por comercio (texto que contiene el
  comercio → categoría y, opcionalmente, bolsa); sin regla, el gasto queda sin categoría
  ("pendiente de clasificar", RN-34) en la bolsa de la fuente. Un aviso de una fuente desconocida o
  asignada a una bolsa archivada pasa a "requiere atención".
- **RN-66:** un depósito que sea el salario no se registra solo. **[DECIDIDO]** queda para el ritual de
  fin de mes (RN-51), donde el propietario lo confirma como ingreso base; cualquier otro crédito es un
  extra pendiente (RN-63). **[PROPUESTO]** el propietario define una regla de salario (cuenta de
  destino, rango de monto y días del mes); un aviso acreditado que la cumple se marca "posible salario"
  y no crea ningún ingreso. La regla nunca usa el concepto del aviso (RN-68).
- **RN-67 [DECIDIDO]:** un aviso en dólares se convierte con el **tipo de cambio de venta del BCCR** de
  la fecha del comprobante, y se guarda en el movimiento (RN-57). Si el BCCR no lo entrega, el aviso
  pasa a "requiere atención": nunca se asume ni se reutiliza otro (decisión #14).
- **RN-68 [DECIDIDO]:** el concepto de una transferencia SINPE es texto libre que escribe un tercero:
  es un dato **no confiable**. Se guarda como descripción (hasta 120 caracteres, sin interpretarlo) y
  **nunca** decide la categoría, el tipo de ingreso ni el salario. El nombre del comercio de una compra
  solo se usa en las reglas por comercio de RN-65.

### 18.4 Cuando algo no cuadra
- **RN-69 [DECIDIDO]:** un aviso auténtico que no se puede registrar solo queda guardado como
  **"requiere atención"**, con su motivo, sin crear ningún movimiento y sin borrarse nunca. Motivos:
  formato no reconocido, fuente desconocida, bolsa archivada, mes cerrado, posible duplicado (RN-70),
  datos no válidos (RN-61, punto 5), aviso demasiado antiguo (RN-72) y dólares sin tipo de cambio. El propietario lo resuelve: lo registra
  (con los datos corregidos si hace falta) o lo descarta. Un correo que no es auténtico (remitente no
  permitido o firma inválida) no se guarda: solo se cuenta en los registros, sin datos.
- **RN-70 [DECIDIDO, criterio PROPUESTO]:** si ya existe un gasto vigente registrado a mano con el
  mismo monto en colones, la misma fecha y la misma bolsa, el aviso no se registra solo: pasa a
  "requiere atención" como posible duplicado.
- **RN-71 [DECIDIDO]:** un movimiento creado por un aviso es un movimiento normal: se corrige con
  anulación y registro nuevo (RN-53). Anularlo **no** permite que el mismo aviso lo registre otra vez
  (su llave sigue ocupada, RN-62).
- **RN-72 [PROPUESTO]:** un aviso cuya fecha en el encabezado es más de 7 días anterior a su recepción
  pasa a "requiere atención" (defensa contra el reenvío de correos viejos).
- **RN-73 [PROPUESTO]:** de cada aviso se guardan solo los datos necesarios (llave, fecha, monto,
  moneda, comercio o concepto, fuente, estado) y la huella del correo. **No se guarda el correo
  completo**, ni el nombre del titular ni los enlaces.
- **RN-74 [PROPUESTO]:** los avisos que requieren atención y los posibles salarios se muestran en
  `get_summary` y en el dashboard, igual que el cierre pendiente (RN-49).


---

## Gobernanza

### Qué decide cada documento

| Capa | Documento | Decide |
|---|---|---|
| 1 (más alta) | `.specify/memory/constitution.md` | Reglas de negocio (`RN-xx`), principios y registro de decisiones. |
| 2 | `docs/plan-tecnico.md` | Técnica: stack, arquitectura, esquema de datos, catálogo de tools, requerimientos no funcionales. |
| 3 | `HITOS.md` | Alcance y orden de los hitos, y cuándo se considera terminado cada uno. |
| 4 (más baja) | `specs/NNN-nombre/` | Detalle de un hito: `spec.md`, `plan.md` (delgado) y `tasks.md`. |

**Regla de precedencia:** si dos capas se contradicen, gana la más alta y se corrige la inferior.
Si no está claro cuál aplica, se detiene el trabajo y se pregunta al propietario.

`docs/origen/CONSTITUCION-origen.md` es material de origen archivado y no es fuente de verdad.

El flujo de trabajo y el orden de los hitos están en `HITOS.md`.

### Reglas no negociables

1. **Ningún dato financiero real** se guarda antes de terminar el hito de autenticación (el que
   deja el MCP protegido con OAuth).
2. **La lógica de negocio vive en una capa propia**, independiente de MCP y de la base de datos.
3. **El invariante de integridad (sección 11.4) tiene prueba automática** desde el primer hito
   que registra movimientos de dinero, y debe pasar siempre.
4. **Cada hito incluye sus propias pruebas automáticas** y no se cierra con pruebas fallando. Las
   specs deben pedir las pruebas de forma explícita, porque la plantilla de tareas de Spec Kit las
   trata como opcionales por defecto.
5. **El registro automático solo acepta lo verificado.** El endpoint que recibe avisos bancarios solo
   acepta peticiones firmadas por el propietario y nunca crea un movimiento sin cumplir RN-61. Los
   correos reales del propietario no se suben al repositorio: las pruebas usan avisos sintéticos con
   el formato de cada banco.

### Estados de las decisiones

| Etiqueta | Cómo se trata |
|---|---|
| **[DECIDIDO]** | Firme. |
| **[PROPUESTO]** | Se asume, y se lista en el reporte para que el propietario lo confirme. |
| **[ABIERTO]** | Si una tarea depende de él, se detiene el trabajo y se pregunta. |
| **[APLAZADO]** | No bloquea hasta el hito indicado. |

Los números `RN-xx` no se reutilizan: una regla que deja de valer se marca como derogada y conserva
su número.

### Enmiendas

- Las enmiendas las aprueba el propietario.
- Para cambiar una regla, primero se edita esta constitución (y se anota en el registro de
  cambios) y después se toca el código.
- Versionado semántico:
  - **MAJOR:** eliminar o cambiar de forma incompatible una regla o principio.
  - **MINOR:** agregar una regla o principio.
  - **PATCH:** aclaraciones sin cambio de significado.
- Pasar una decisión de [PROPUESTO] a [DECIDIDO] sin cambiar el significado de la regla es un
  cambio PATCH.
- Si una enmienda toca una regla `RN-xx`, se revisan las specs que la citan.

**Versión**: 2.0.0 | **Ratificada**: 2026-11-09 | **Última enmienda**: 2026-12-09

---

## Registro de cambios

| Versión | Fecha | Cambio |
|---|---|---|
| 1.0.0 | 2026-11-09 | Ratificación inicial, derivada del documento de origen v0.3. |
| 1.0.1 | 2026-11-10 | PATCH aprobado por el propietario: la decisión #12 (detalles de monedas) pasa a resuelta (sección 14.1.1) y RN-56 y RN-57 pasan de [PROPUESTO] a [DECIDIDO] (RN-55 ya lo estaba). No cambia el significado de ninguna regla. |
| 1.0.2 | 2026-11-10 | PATCH aprobado por el propietario: se resuelve el punto (d) de la decisión #12 (sección 14.1.1): un pago de gasto fijo en USD exige el tipo de cambio indicado en ese pago; si falta, error, sin asumirlo ni reutilizar el último. No cambia el significado de ninguna regla. |
| 1.0.3 | 2026-11-11 | PATCH aprobado por el propietario: la decisión #11 (metas por bolsa) pasa a resuelta (sección 14.1.2) y RN-22 pasa de [PROPUESTO] a [DECIDIDO]. RN-24, RN-28 y RN-29 siguen [PROPUESTO]. No cambia el significado de ninguna regla. |
| 1.0.4 | 2026-11-11 | PATCH aprobado por el propietario: RN-58 (aviso del efecto de una transferencia sobre el avance de la meta) pasa de [PROPUESTO] a [DECIDIDO]. No cambia el significado de ninguna regla. |
| 1.0.5 | 2026-11-11 | PATCH aprobado por el propietario: RN-51 (el cierre del mes que termina y el reparto del salario nuevo forman un solo ritual de fin de mes) pasa de [PROPUESTO] a [DECIDIDO]. No cambia el significado de ninguna regla. |
| 2.0.0 | 2026-12-09 | **MAJOR**, solicitado por el propietario (preferencias del 2026-11-14 y decisiones del 2026-12-09): registro automático de movimientos desde los avisos por correo de BAC y BN. Cambia el principio 3.1 (excepción para avisos verificados), aclara el 3.2, amplía el 10 y agrega el 11; cambia 2.2 (la lectura de avisos deja de estar fuera del alcance) y adapta 1, 2.1 y 2.3; la decisión #12 (a) tiene una excepción para avisos en USD (decisión #14); agrega las decisiones #13 a #16, la sección 18 (RN-60 a RN-74, de los cuales RN-65, 66, 70, 72, 73 y 74 con partes [PROPUESTO]), tres términos del glosario y la regla no negociable 5. No modifica ninguna regla `RN-xx` existente. |
