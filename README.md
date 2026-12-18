# Puro Pockets

Aplicación personal de finanzas que se usa conversando con Claude a través de un servidor MCP.
Este repositorio está en el **Hito 3 (Autenticación)**: el servidor MCP y la base de datos se
levantan con un solo comando, una tool `ping` informa si ambos están operativos, en el homelab un
túnel de Cloudflare publica el servidor en `https://mcp.puropockets.space/mcp`, y solo el propietario
puede usarlo: el servidor incluye un servidor de autorización OAuth propio. Todavía no hay tools con
datos financieros (ver [HITOS.md](HITOS.md)).

- Desarrollo en tu equipo: secciones 1 a 5.
- Despliegue en el homelab: sección [Despliegue en el homelab](#despliegue-en-el-homelab-hito-2).
- Contraseña, conector de Claude y revocación: sección [Autenticación](#autenticación-hito-3).

Documentos del proyecto: [constitución](.specify/memory/constitution.md) (reglas),
[plan técnico](docs/plan-tecnico.md) (técnica) y [HITOS.md](HITOS.md) (hoja de ruta).

## Requisitos

- [Docker Desktop](https://docs.docker.com/desktop/) con Docker Compose (en Windows, con WSL 2).
- [uv](https://docs.astral.sh/uv/) (gestor de Python; instala la versión de Python que haga falta).
- Puertos `5432` y `8000` libres en `127.0.0.1`.

## 1. Configurar

```powershell
git clone <url-del-repositorio> puro-pockets
cd puro-pockets
copy .env.example .env        # en Linux o macOS: cp .env.example .env
```

Edita `.env` y cambia `cambia-esta-contrasena` por una contraseña propia, **en las dos líneas** donde
aparece (`POSTGRES_PASSWORD` y `DATABASE_URL`). Usa solo letras, números, `-` y `_`: otros caracteres
(como `@`, `:` o `/`) rompen la URL de conexión. `.env` nunca se sube al repositorio.

## 2. Levantar los servicios

```powershell
docker compose up -d --build
docker compose ps
```

Debe mostrar `db` como `healthy` y `mcp` como `running`, con los puertos publicados solo en
`127.0.0.1` (`127.0.0.1:5432` y `127.0.0.1:8000`).

## 3. Aplicar las migraciones

```powershell
docker compose exec mcp alembic upgrade head
```

> **⚠️ `alembic downgrade` borra datos.** Bajar una migración elimina sus tablas y todo lo que
> contienen. **Nunca** lo ejecutes en el homelab ni con datos reales. Desde el Hito 4, el downgrade de
> `0003_budget` se niega a correr si las tablas del presupuesto tienen datos; solo continúa con
> `ALLOW_DESTRUCTIVE_DOWNGRADE=true`, y únicamente después de un respaldo
> ([Respaldo manual](#respaldo-manual-de-la-base)). Las pruebas automáticas de migraciones usan su
> propia base temporal y no necesitan este comando.

Solo en el equipo de desarrollo, sin datos que conservar, para revertir y volver a aplicar:

```powershell
docker compose exec mcp alembic downgrade base
docker compose exec mcp alembic upgrade head
```

## 4. Comprobar que está vivo (`ping`)

```powershell
uv run python scripts/ping.py
```

Desde el Hito 3, `/mcp` exige un token OAuth. Sin token, el script comprueba que el servidor responde
y pide autenticación:

```json
{"server": "ok", "auth": "required"}
```

Con un token de acceso (en la variable de entorno `MCP_ACCESS_TOKEN`, nunca como argumento), llama a
`ping` y responde `{"server": "ok", "database": "ok", "detail": null}`. Si la base no responde,
`ping` contesta igual, en menos de 5 segundos, con `"database": "error"` y un motivo breve. Las
pruebas automáticas (`uv run pytest`) recorren el flujo OAuth completo y llaman a `ping` con token.
El servidor escucha en `http://127.0.0.1:8000/mcp` (Streamable HTTP).

## 5. Pruebas y estilo

La primera vez, `uv sync` instala las dependencias exactas de `uv.lock`.

```powershell
uv sync
uv run pytest -m "not integration"   # pruebas unitarias (lo mismo que corre en GitHub)
uv run pytest                        # unitarias + integración (requiere los servicios levantados)
uv run ruff check .
uv run ruff format --check .
```

En cada push, GitHub Actions corre `ruff`, las pruebas unitarias (incluida la API del dashboard) y,
para el frontend del dashboard, lint, tipos, pruebas de componentes y la compilación
([.github/workflows/ci.yml](.github/workflows/ci.yml)). Las pruebas de Playwright y axe del
dashboard corren solo en el equipo de desarrollo (`cd web; npm run e2e`).

Las pruebas de integración que usan la base crean una **base temporal propia**
(`pp_test_<aleatorio>`) en el Postgres local y la borran al terminar: no tocan tus datos de
desarrollo, y se niegan a correr contra cualquier otra base. Usan solo datos sintéticos.

## Detener y borrar datos

```powershell
docker compose down        # detiene; los datos se conservan en el volumen pgdata
docker compose down -v     # detiene y BORRA los datos de la base (irreversible)
```

> **⚠️ `docker compose down -v` borra el volumen de la base.** Úsalo solo en el equipo de desarrollo
> y nunca donde haya datos reales (el homelab). En el homelab, para detener, usa
> `docker compose down` (sin `-v`).

## Respaldo manual de la base

Desde el Hito 4 la base guarda datos financieros reales. Hasta que llegue el respaldo automático
(Hito 11), haz un respaldo manual antes de cualquier operación riesgosa (actualizar, migrar) y de
vez en cuando. El archivo va **fuera del repositorio** (por ejemplo, en `~/respaldos`); el
`.gitignore` también ignora `*.dump` por si acaso.

```bash
# En el homelab, desde la carpeta del repositorio
mkdir -p ~/respaldos
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc'   > ~/respaldos/puro-pockets-$(date +%Y%m%d-%H%M).dump
ls -lh ~/respaldos                      # el archivo no debe pesar 0 bytes
# Verificar que se puede leer (lista las tablas que contiene)
docker compose exec -T db pg_restore -l < ~/respaldos/puro-pockets-AAAAMMDD-HHMM.dump | grep "TABLE DATA"
```

Estos comandos son para bash (el homelab). En PowerShell de Windows la redirección `>` re-codifica
la salida y daña un archivo binario: allí genera el respaldo dentro del contenedor
(`pg_dump ... -Fc -f /tmp/respaldo.dump`) y cópialo con `docker compose cp db:/tmp/respaldo.dump .`.

Restaurar (solo en una base vacía; borra lo que haya en las tablas que restaura):

```bash
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists'   < ~/respaldos/puro-pockets-AAAAMMDD-HHMM.dump
```

El respaldo contiene tus datos financieros: guárdalo en un lugar privado y no lo subas a ningún
repositorio.

## Despliegue en el homelab (Hito 2)

Arquitectura: `Claude → https://mcp.puropockets.space → Cloudflare → túnel (contenedor cloudflared en
el homelab) → http://mcp:8000 (red interna de Docker) → servidor MCP → base de datos`. El homelab no
abre puertos hacia internet: el túnel sale hacia Cloudflare. Los puertos del servidor y de la base solo
se publican en `127.0.0.1` del propio homelab.

> **Token del túnel:** solo existe en el `.env` del homelab. Nunca lo pegues en el repositorio, en un
> chat (incluido Claude), en issues ni en capturas. No ejecutes `docker compose config` sin opciones en
> el homelab: imprime las variables del `.env`, incluido el token. Si se filtra, rótalo en Cloudflare
> (ver "Si el token se filtra").

> **Riesgo aceptado en este hito:** la URL es pública y no tiene autenticación; solo expone `ping`, que
> no contiene datos. Si prefieres, apaga el túnel entre pruebas con `docker compose stop cloudflared`.
> La autenticación llega en el Hito 3.

Haz los pasos en orden. Cada uno dice cómo comprobar que quedó bien.

### Paso 1. Agregar el dominio a Cloudflare

1. Crea una cuenta en [Cloudflare](https://dash.cloudflare.com/) (plan gratuito).
2. **Add a domain** → `puropockets.space` → plan **Free**.
3. Cloudflare importa los registros DNS que encuentre. **Compáralos con los de Namecheap**
   (Namecheap → Domain List → Manage → Advanced DNS) y agrega a mano en Cloudflare los que falten,
   sobre todo correo (`MX`, `TXT` de SPF/DKIM/DMARC) y verificaciones de otros servicios.
4. Anota los **dos nameservers** que te asigna Cloudflare (algo como `xxx.ns.cloudflare.com`).

**Comprobación:** los registros DNS en Cloudflare coinciden con los de Namecheap.

### Paso 2. DNSSEC y nameservers en Namecheap

1. En Namecheap → Domain List → Manage → **Advanced DNS**: si **DNSSEC** está activado,
   **desactívalo antes** de cambiar los nameservers (si no, el dominio deja de resolver).
2. En **Domain** → **Nameservers** → **Custom DNS** → pega los dos nameservers de Cloudflare → guarda.
3. Espera a que Cloudflare marque el dominio como **Active** (de minutos a 24 horas; te avisa por
   correo).
4. Opcional, después de que esté activo: activa DNSSEC en Cloudflare (DNS → Settings) y copia el
   registro **DS** que te muestra en Namecheap (Advanced DNS → DNSSEC).

**Comprobación:** el dominio aparece como **Active** en Cloudflare.

### Paso 3. Crear el túnel y el nombre público

1. En Cloudflare → **Zero Trust** → **Networks** → **Tunnels** → **Create a tunnel** →
   **Cloudflared** → nombre `puro-pockets`.
2. En la pantalla de instalación, elige **Docker**. Verás un comando con `--token eyJ...`: **no lo
   ejecutes**. Copia solo el valor del token; lo pegarás en el paso 5, en el `.env` del homelab.
3. **Public hostname** (o "Route traffic"):
   - Subdomain: `mcp` · Domain: `puropockets.space` · Path: vacío.
   - Service: **HTTP** · URL: `mcp:8000`.
   - No cambies **HTTP Host Header** en las opciones avanzadas: el servidor solo acepta el `Host`
     `mcp.puropockets.space`, que el túnel reenvía tal cual.
4. Guarda. El túnel aparecerá como **Inactive** o **Down** hasta que arranque en el homelab.

**Comprobación:** en Cloudflare → DNS existe un registro `mcp` de tipo `CNAME` hacia
`<id>.cfargotunnel.com`, creado por el túnel.

### Paso 4. Docker en el homelab

1. Instala Docker Engine con el plugin de Compose siguiendo la
   [guía oficial para tu distribución](https://docs.docker.com/engine/install/).
2. Haz que Docker arranque con el sistema (necesario para que todo vuelva solo tras un reinicio):

   ```bash
   sudo systemctl enable --now docker
   ```

3. Opcional: usa Docker sin `sudo` con `sudo usermod -aG docker $USER` (cierra la sesión y vuelve a
   entrar).

**Comprobación:** `docker --version` y `docker compose version` responden, y
`systemctl is-enabled docker` dice `enabled`.

### Paso 5. Desplegar en el homelab

```bash
git clone <url-del-repositorio> puro-pockets
cd puro-pockets
git switch <rama-o-etiqueta-a-desplegar>    # por ejemplo, la etiqueta del Hito 2
cp .env.example .env
nano .env                                   # o el editor que prefieras
```

En el `.env` del homelab:

- Cambia `cambia-esta-contrasena` por una contraseña propia en `POSTGRES_PASSWORD` y en
  `DATABASE_URL` (solo letras, números, `-` y `_`).
- `CF_TUNNEL_TOKEN=` → pega el token del paso 3 (sin comillas ni espacios).
- `COMPOSE_PROFILES=tunnel` (esto activa el contenedor del túnel).
- Deja `MCP_PUBLIC_HOSTNAME=mcp.puropockets.space`.

Protege el archivo y levanta todo:

```bash
chmod 600 .env
docker compose up -d --build
docker compose exec mcp alembic upgrade head
docker compose ps
```

**Comprobación:** `docker compose ps` muestra `db`, `mcp` y `cloudflared` como **healthy** (el túnel
puede tardar hasta un minuto). En Cloudflare, el túnel pasa a **Healthy**.

### Paso 6. Probar `ping` en el homelab y desde fuera

En el homelab (no necesita uv; usa el cliente que viene en la imagen):

```bash
docker compose exec mcp python scripts/ping.py
```

Desde tu equipo de desarrollo (cualquier red):

```powershell
uv run python scripts/ping.py --url https://mcp.puropockets.space/mcp
```

**Comprobación:** ambos responden `{"server": "ok", "auth": "required"}` (desde el Hito 3 hace falta
token para llamar a `ping`: el servidor responde y pide autenticación).

### Paso 7. Conector en claude.ai

Desde el Hito 3 el conector se agrega **con inicio de sesión**: sigue la sección
[Autenticación](#autenticación-hito-3), paso 3.

**Comprobación:** en una conversación nueva, pide "Llama a la tool ping de Puro Pockets" y Claude
muestra el resultado con `database: ok`.

### Paso 8. Prueba con datos móviles (criterio del hito)

Desde el celular, **con el wifi apagado**, abre Claude, usa el conector y pide que llame a `ping`.

**Comprobación:** responde con `database: ok`.

### Paso 9. Prueba de reinicio (criterio del hito)

```bash
sudo reboot
```

Cuando el homelab vuelva, sin tocar nada: `docker compose ps` debe mostrar los tres servicios
**healthy**, y Claude debe poder llamar a `ping` **sin reconfigurar el conector** y con la misma URL.

### Paso 10. Medir la memoria en el homelab

Con todo levantado y estabilizado (unos minutos después de arrancar):

```bash
docker stats --no-stream
# Desde el Hito 3, sin token cada llamada recibe 401 (carga ligera). Para medir con ping real,
# pide a Claude que llame a ping 20 veces y mide después.
for i in $(seq 1 20); do docker compose exec -T mcp python scripts/ping.py > /dev/null; done
docker stats --no-stream
```

Anota los valores de `db`, `mcp` y `cloudflared` (en reposo y tras 20 `ping`) en la tabla "Medición de
memoria" de [docs/plan-tecnico.md](docs/plan-tecnico.md), con la fecha y el equipo.

### Comprobar que el túnel está sano

| Qué mirar | Comando o lugar | Sano |
|---|---|---|
| Estado de los servicios | `docker compose ps` | `cloudflared` y `mcp` **healthy** |
| Salud del túnel (detalle) | `docker inspect --format '{{json .State.Health.Status}}' puro-pockets-cloudflared-1` | `"healthy"` |
| Conexiones del túnel | `docker compose logs --tail 30 cloudflared` | líneas `Registered tunnel connection` |
| Panel de Cloudflare | Zero Trust → Networks → Tunnels | **Healthy** |
| Una sola réplica | Zero Trust → Networks → Tunnels → `puro-pockets` → Connectors | **un único conector** (el homelab) |
| De punta a punta | `uv run python scripts/ping.py --url https://mcp.puropockets.space/mcp` | `"auth": "required"`; y `ping` desde Claude con `database: ok` |

Si `cloudflared` no queda sano:

- Logs con `requires the ID or name of the tunnel`: falta `CF_TUNNEL_TOKEN` en el `.env`.
- Logs con errores de autenticación o `Unauthorized`: el token es inválido o fue rotado.
- `cloudflared` no aparece en `docker compose ps`: falta `COMPOSE_PROFILES=tunnel` en el `.env`.
- Desde fuera responde `Invalid Host header` (421): revisa que el nombre público sea
  `mcp.puropockets.space` y que no se haya configurado **HTTP Host Header** en Cloudflare.

### Actualizar el despliegue

```bash
cd puro-pockets
git fetch
# Antes: respaldo manual (sección "Respaldo manual de la base")
git switch <rama-o-etiqueta-nueva>      # o: git pull, si sigues una rama
docker compose up -d --build            # reconstruye mcp y recrea lo que cambió
docker compose exec mcp alembic upgrade head
docker compose ps                       # todo healthy
docker compose exec mcp python scripts/ping.py
```

Si cambió `.env.example`, compáralo con tu `.env` (`diff .env.example .env`; ojo: muestra tu token en
pantalla, hazlo en privado) y agrega las variables nuevas. La URL del conector no cambia.

### Si el token se filtra

1. Cloudflare → Zero Trust → Networks → Tunnels → `puro-pockets` → **Refresh token** (o elimina el
   túnel y crea otro con el mismo nombre público).
2. Pon el token nuevo en el `.env` del homelab y ejecuta `docker compose up -d cloudflared`.

## Autenticación (Hito 3)

`/mcp` solo responde a quien tenga un token emitido tras iniciar sesión con **tu contraseña**. El
propio servidor es el servidor de autorización (OAuth 2.1 con PKCE). Detalles técnicos en
[docs/plan-tecnico.md](docs/plan-tecnico.md) ("Autenticación OAuth").

> La contraseña nunca se guarda en ningún lado: en el `.env` solo va su **hash**. No la escribas en
> chats, archivos ni comandos.

### 1. Ajustar argon2 y generar el hash (en el homelab)

Mide cuánto tarda una verificación con los parámetros por defecto (no pide contraseña):

```bash
docker compose exec mcp python scripts/hash_password.py --benchmark
```

Debe dar **menos de 1 segundo**. Si da más, baja los parámetros y vuelve a medir, por ejemplo:

```bash
docker compose exec mcp python scripts/hash_password.py --benchmark --time-cost 2 --memory-kib 32768
```

No bajes de `--time-cost 2` ni de `--memory-kib 19456`. Con los parámetros elegidos, genera el hash:
te pide la contraseña dos veces sin mostrarla e imprime solo la línea para el `.env`.

```bash
docker compose exec mcp python scripts/hash_password.py      # con los mismos parámetros
```

Pega la línea en el `.env` del homelab **tal cual, entre comillas simples** (el hash tiene `$`):

```bash
OWNER_PASSWORD_HASH='$argon2id$v=19$m=...'
```

### 2. Actualizar el despliegue

```bash
git fetch && git switch <rama-o-etiqueta-del-hito-3>
docker compose up -d --build
docker compose exec mcp alembic upgrade head      # crea las tablas de autenticación (0002)
docker compose logs mcp | grep -E "OAuth:|OWNER_PASSWORD_HASH"
```

**Comprobación:** aparece `OAuth: emisor=https://mcp.puropockets.space ...` y **no** aparece el aviso
`OWNER_PASSWORD_HASH vacío o inválido`.

### 3. Conectar claude.ai

1. **Quita el conector del Hito 2** (el de "No sign-in"): claude.ai no permite cambiar la
   autenticación de un conector existente.
2. **Abre el registro** de clientes solo mientras agregas el conector: en el `.env` del homelab pon
   `OAUTH_REGISTRATION_ENABLED=true` y ejecuta `docker compose up -d`.
3. En claude.ai → **Customize** → **Connectors** → **Add custom connector**:
   - URL: `https://mcp.puropockets.space/mcp`.
   - Authentication: **Sign in now**.
   - OAuth client: **Register automatically**.
4. Se abre la página de Puro Pockets. **Comprueba que diga "Al aceptar volverás a: claude.ai"** (o
   `claude.com`), escribe tu contraseña e inicia sesión.
5. En una conversación nueva pide: "Llama a la tool ping de Puro Pockets". Debe responder con
   `database: ok`.
6. **Cierra el registro:** `OAUTH_REGISTRATION_ENABLED=false` en el `.env` y `docker compose up -d`.

Registros útiles (no contienen contraseñas ni tokens):

```bash
docker compose logs --since 30m mcp | grep -E "Cliente registrado|Registro rechazado|Inicio de sesión|Código emitido|Tokens emitidos|Refresco|Revocación"
```

### Desconectar, reconectar y revocar

- **Desconectar y reconectar** desde claude.ai (Customize → Connectors) vuelve a pedir el inicio de
  sesión. Si al reconectar Claude intenta registrarse otra vez y falla con el registro cerrado, ábrelo
  un momento (paso 3.2) y ciérralo después.
- **Revocar todo el acceso** (por ejemplo, si perdiste un dispositivo):

  ```bash
  docker compose exec mcp python scripts/revoke_tokens.py --yes
  ```

  El conector pedirá iniciar sesión de nuevo. Si además sospechas que alguien conoce tu contraseña,
  genera un hash nuevo (paso 1) y reinicia con `docker compose up -d`.

### Probar el refresco de tokens

1. En el `.env`: `OAUTH_SHORT_LIFETIMES=true` (acceso de 2 minutos, refresco de 15) y
   `docker compose up -d`.
2. Desconecta y reconecta el conector (los tokens nuevos usan las duraciones cortas).
3. Llama a `ping` desde Claude, espera más de 2 minutos y vuelve a llamarlo: debe seguir funcionando,
   y en los registros aparece `Refresco: client_id=...`.
4. Vuelve a `OAUTH_SHORT_LIFETIMES=false`, `docker compose up -d`, y reconecta el conector.

### Si el registro automático falla: cliente propio

1. En el homelab: `docker compose exec mcp python scripts/register_client.py` → imprime un
   `client_id` (no es secreto).
2. En claude.ai, al agregar el conector, elige **Use your own OAuth client**, pega el `client_id` y
   deja el secreto **vacío**.

### Si el conector no completa el inicio de sesión

No cambies la configuración a ciegas. Guarda los registros de los últimos minutos (no contienen
secretos) y revísalos o compártelos:

```bash
docker compose logs --since 15m mcp > registros-oauth.txt
```

## Presupuesto (Hito 4)

Bolsas, porcentajes por mes y saldo inicial. Todas las tools exigen el inicio de sesión del Hito 3.

| Tool | Qué hace |
|---|---|
| `set_allocation` | Guarda los porcentajes de un mes (todas las bolsas activas; suma exactamente 100; solo mes actual o futuros). |
| `get_allocation` | Consulta los porcentajes de un mes; si no tiene, los del mes anterior más cercano, indicando de cuál. |
| `preview_initial_balance` | Vista previa del saldo inicial (no guarda nada). |
| `load_initial_balance` | Carga el saldo inicial **una sola vez**; exige `confirm=true` (sin él solo muestra la vista previa). |
| `list_bolsas` | Bolsas con su saldo: acumulable = saldo; consumo = disponible del mes actual. |

- **Bolsas iniciales:** Necesidades (consumo), Ahorro (acumulable) y Gustos (consumo). Los
  porcentajes los defines tú desde Claude, por ejemplo: "Define los porcentajes de este mes:
  Necesidades 50, Ahorro 30, Gustos 20".
- **Mes actual:** según `APP_TIMEZONE` (por defecto `America/Costa_Rica`).
- **Saldo inicial:** pertenece al mes en que lo cargas y no cuenta como ingreso del mes. Revisa bien la
  vista previa: no hay forma de borrarlo; un error se corrige anulándolo con `void_transaction`
  (Hito 5) y cargándolo de nuevo.
- **Actualizar el homelab:** haz un [respaldo](#respaldo-manual-de-la-base), luego
  `git pull`, `docker compose up -d --build` y `docker compose exec mcp alembic upgrade head`.

## Movimientos (Hito 5)

Salario, gastos en colones o dólares, anulación y consultas. Todas las tools exigen el inicio de
sesión del Hito 3.

| Tool | Qué hace |
|---|---|
| `preview_income` | Vista previa del salario: mes presupuestario y reparto por bolsa (no guarda nada). |
| `add_income` | Registra el salario y lo reparte con los porcentajes del mes siguiente a su fecha (u otro mes indicado); exige `confirm=true` y `operation_id`. |
| `add_expense` | Registra un gasto contra cualquier bolsa; si la deja en negativo, se guarda y avisa. |
| `void_transaction` | Anula un ingreso o gasto con motivo (sin borrarlo), solo si su mes está abierto; exige `confirm=true` para anular. |
| `get_bolsa_status` | Asignado, gastado, disponible y % usado (consumo) o saldo (acumulable) de una bolsa. |
| `get_summary` | Resumen del mes: ingresos (sin saldo inicial), gastos y estado de cada bolsa. |
| `top_categories` | En qué categorías gastas más en el mes. |
| `list_transactions` | Movimientos recientes con su referencia (`I-3`, `G-12`); 20 por defecto, máximo 100. |
| `create_category` / `list_categories` | Categorías de gasto con su bolsa por defecto. |

- **Dólares:** cada movimiento en USD necesita el tipo de cambio que tú indiques; si falta, se rechaza
  (nunca se asume). El equivalente en colones se calcula una vez (redondeo half-up) y no cambia
  después. Rango aceptado: `USD_RATE_MIN`..`USD_RATE_MAX` (por defecto 300 a 1000 colones por dólar).
  Los decimales viajan como texto (`"10.50"`, `"512.34"`); Claude lo hace solo.
- **Salario de fin de mes:** el del 30 de noviembre se reparte con los porcentajes de diciembre.
- **Reintentos:** cada escritura lleva una clave de operación (`operation_id`); si Claude repite la
  misma llamada, no se duplica.
- **Nada se borra:** la base rechaza borrar o editar movimientos; solo se anulan.
- **Migración `0004_movements`:** conserva tus datos del Hito 4 (el saldo inicial queda en colones).
  Haz un [respaldo](#respaldo-manual-de-la-base) antes de aplicarla. Su downgrade se niega si hay
  gastos o anulaciones, salvo con `ALLOW_DESTRUCTIVE_DOWNGRADE=true` (solo en desarrollo).

## Extras y gastos fijos (Hito 6)

| Tool | Qué hace |
|---|---|
| `register_extra_income` | Registra un ingreso extra: queda pendiente y "sin asignar" (no suma a ninguna bolsa), en el mes de su fecha. |
| `get_allocation_context` | Datos del mes del extra (solo agregados) para que Claude proponga un reparto. |
| `confirm_allocation` | Sin `confirm`: vista previa en colones y `preview_token`. Con `confirm=true`, el token y `operation_id`: reparte el extra (una sola vez). |
| `manage_recurring` | Gastos fijos: `crear`, `listar`, `actualizar`, `desactivar` (nunca se borran). Referencia `F-n`. |
| `list_pending_recurring` | Fijos que faltan pagar en el mes (vencimiento y atraso) y los ya pagados. |

- **Quién decide:** Claude propone el reparto del extra con una explicación breve; la app no
  recomienda. Claude te muestra la vista previa y solo confirma cuando la apruebas de forma
  explícita. Si un reparto quedó mal, se anula el extra con `void_transaction` y se registra de nuevo.
- **Pagar un fijo:** "pagué el internet" → `add_expense` con `recurring`. Sin monto se usa el de la
  plantilla para ese mes; un fijo admite un solo pago vigente por mes. Un fijo en dólares pide el
  tipo de cambio de ese pago, siempre.
- **Cambiar el monto de un fijo** vale desde el mes siguiente; los meses anteriores conservan el suyo.
- **"Sin asignar":** `get_summary` y `list_transactions` muestran cuántos extras faltan repartir y
  su total (los de USD aparte).
- **Migración `0005_extras_recurring`:** conserva tus datos del Hito 5. Haz un
  [respaldo](#respaldo-manual-de-la-base) antes de aplicarla. Su downgrade se niega si hay gastos
  fijos, extras o pagos enlazados, salvo con `ALLOW_DESTRUCTIVE_DOWNGRADE=true` (solo en desarrollo).

## Bolsas flexibles y metas (Hito 7)

| Tool | Qué hace |
|---|---|
| `preview_rebalance` | Cómo quedarían los porcentajes al crear o archivar una bolsa (no guarda nada). |
| `create_bolsa` | Crea una bolsa y reajusta los porcentajes en una sola operación (vista previa, luego `confirm=true`). |
| `archive_bolsa` | Archiva una bolsa con saldo cero y redistribuye su porcentaje (vista previa, luego `confirm=true`). |
| `create_goal` | Crea una meta (referencia `M-n`) en una bolsa acumulable; una sola meta activa por bolsa. |
| `get_goal_progress` | Avance (saldo de la bolsa), faltante, excedente y los números para estimar una fecha. |
| `update_goal` | Cambia el monto o la fecha, o pausa o reactiva una meta. |

- **Estrategias de reajuste:** proporcional (todas cambian en proporción), desde una bolsa (solo una
  cede o recibe) o manual (das el reparto completo). Siempre suman 100.
- **Desde cuándo:** una bolsa nueva aplica desde el mes siguiente, o desde el actual si lo pides.
  Los repartos ya hechos no cambian.
- **Archivar:** solo con saldo cero; para vaciar una bolsa con dinero se usa una transferencia
  (Hito 8). Una bolsa archivada no se borra, no se reactiva y no recibe gastos, repartos ni
  transferencias. Sus metas se archivan con ella.
- **Metas:** no tienen dinero propio; su avance es el saldo de la bolsa. Pasan a "lograda" al
  alcanzar el objetivo y se quedan así aunque después gastes. Claude puede estimar una fecha y
  sugerir qué hacer con un excedente, siempre con tu confirmación.
- **Migración `0006_pockets_goals`:** conserva tus datos del Hito 6. Haz un
  [respaldo](#respaldo-manual-de-la-base) antes de aplicarla. Su downgrade se niega si hay metas o
  bolsas archivadas, salvo con `ALLOW_DESTRUCTIVE_DOWNGRADE=true` (solo en desarrollo).

## Transferencias entre bolsas (Hito 8)

| Tool | Qué hace |
|---|---|
| `preview_transfer` | Cómo quedarían las dos bolsas y el efecto en el avance de sus metas (no guarda nada). |
| `transfer_between_bolsas` | Mueve colones entre bolsas (vista previa, luego `confirm=true` con la ficha). Referencia `T-n`. |

- **Siempre en colones y con la fecha de hoy.** Motivos: `cubrir_sobregasto`, `reasignacion` o
  `ajuste` (`cierre_de_mes` solo lo usa el cierre de mes). Nota opcional de hasta 140 caracteres.
- **No se mueve más de lo disponible** en el origen: el saldo si es acumulable, el disponible del
  mes si es de consumo. Desde una bolsa en negativo no se transfiere.
- **No se editan ni se borran.** Un error se corrige con otra transferencia en sentido contrario.
- **Presupuesto ajustado:** `get_bolsa_status`, `get_summary` y el contexto de los extras muestran el
  presupuesto original, lo recibido y lo enviado, el ajustado, lo gastado y lo disponible.
- **Sobregasto:** cuando un gasto deja una bolsa en negativo, Claude te propone cubrirlo con una
  transferencia y espera tu aprobación.
- **Archivar una bolsa con dinero:** primero vacíala con una transferencia (motivo `reasignacion`).
- **Migración `0007_transfers`:** conserva tus datos del Hito 7. Haz un
  [respaldo](#respaldo-manual-de-la-base) antes de aplicarla. Su downgrade se niega si hay
  transferencias, salvo con `ALLOW_DESTRUCTIVE_DOWNGRADE=true` (solo en desarrollo).

## Cierre de mes (Hito 9)

| Tool | Qué hace |
|---|---|
| `preview_month_close` | Sin propuesta: sobrante o déficit de cada bolsa de consumo, saldo y meta de cada acumulable, extras y fijos pendientes. Con propuesta: cómo queda todo y la ficha (no guarda nada). |
| `close_month` | Cierra el mes en una sola operación (vista previa, luego `confirm=true` con la ficha). |
| `set_surplus_destination` | Guarda (o quita) la acumulable sugerida para el sobrante de una bolsa de consumo. |

- **Ritual de fin de mes:** cuando `get_summary` o `list_bolsas` avisan de un cierre pendiente,
  Claude te muestra la vista previa, te propone cómo cubrir los déficits y a dónde mandar los
  sobrantes, espera tu aprobación explícita, cierra el mes y después registra el salario del mes
  siguiente (y los porcentajes, si cambian).
- **Cuándo y en qué orden:** un mes se cierra desde su último día, siempre en orden (no se cierra uno
  sin haber cerrado el anterior, aunque esté vacío) y sin extras pendientes (repártelos o anúlalos
  antes). Los gastos fijos pendientes solo avisan.
- **Primero los déficits:** se cubren con los sobrantes de las bolsas de consumo; solo si ya están
  usados puede cubrirse desde el saldo de una acumulable, y eso es opcional. Lo que no se cubre queda
  como "sobregasto no cubierto"; lo que no se destina, como "sobrante no destinado". Las dos cosas se
  ven en la vista previa, en la respuesta y en `get_summary` del mes.
- **Un mes cerrado no se toca:** rechaza gastos, ingresos, extras, repartos, transferencias y
  anulaciones de ese mes (y de los anteriores), incluidos los de hoy si se cerró hoy. El salario del
  último día es del mes siguiente, así que se registra sin problema.
- **No se reabre:** no hay tool para reabrir ni borrar un cierre, y la base lo impide. Si después
  descubres un error de un mes cerrado, corrígelo en un mes abierto: con una transferencia (motivo
  `ajuste`) entre las bolsas afectadas o con un movimiento nuevo (por ejemplo, el gasto olvidado con
  la fecha de hoy).
- **Las bolsas de consumo empiezan cada mes en cero** más lo que reciban.
- **Migración `0008_month_closures`:** conserva tus datos del Hito 8 y no cierra ningún mes. Haz un
  [respaldo](#respaldo-manual-de-la-base) antes de aplicarla. Se niega a aplicar si alguna
  transferencia tiene un mes distinto del de su fecha. Su downgrade se niega si hay meses cerrados,
  salvo con `ALLOW_DESTRUCTIVE_DOWNGRADE=true` (solo en desarrollo).

## Dashboard (Hito 10)

Página web **privada y de solo lectura** con tus cifras: resumen del mes, bolsas y metas,
movimientos con filtros, gasto por categoría, evolución de 6 meses y gastos fijos. Muestra lo mismo
que Claude (usa las mismas consultas que las tools). La sirve el servicio `dashboard` de Compose
(API en `/api` y la página). Se entra de dos formas: por túnel SSH (local) o desde cualquier lugar por
`dash.puropockets.space`, siempre detrás de **Cloudflare Access** y de tu contraseña (decisión del
2026-11-12). Contrato y decisiones: [specs/010-dashboard/plan.md](specs/010-dashboard/plan.md) y la
sección "Dashboard" de [docs/plan-tecnico.md](docs/plan-tecnico.md).

> Antes de empezar en el homelab: [respaldo manual](#respaldo-manual-de-la-base). Ningún paso
> modifica tus datos, pero el rol nuevo se crea en la base real.

### 1. Crear el rol de solo lectura (una vez, en el homelab)

El script crea el rol `puro_dashboard`: puede leer las tablas de negocio y nada más (no escribe, no
crea objetos y no puede leer las tablas `oauth_*`). No contiene contraseñas.

```bash
# Desde la carpeta del repositorio, con la base levantada
docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    < scripts/create_dashboard_role.sql
# Fija tú la contraseña del rol (te la pide dos veces; no queda en el historial)
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\password puro_dashboard"'
```

Se puede volver a ejecutar (es idempotente). Si una migración futura agrega una tabla de negocio
que el dashboard deba leer, se agrega al script y se ejecuta de nuevo.

### 2. Generar el secreto de la sesión

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 3. Completar el `.env` del homelab

Agrega (ver [.env.example](.env.example)); el dashboard usa la misma contraseña del propietario
(`OWNER_PASSWORD_HASH`, Hito 3), no crea otra:

```bash
COMPOSE_PROFILES=tunnel,dashboard
DASHBOARD_DATABASE_URL=postgresql+psycopg://puro_dashboard:<la-contraseña-del-paso-1>@db:5432/puro_pockets
DASHBOARD_SESSION_SECRET=<el-valor-del-paso-2>
DASHBOARD_BIND_IP=127.0.0.1        # o la IP de Tailscale del homelab (100.x.y.z), nunca 0.0.0.0
DASHBOARD_PORT=8080
DASHBOARD_COOKIE_SECURE=true       # false solo si entras por http a una IP de Tailscale o de la LAN
```

Si la contraseña del rol tiene caracteres especiales (`@`, `:`, `/`, `%`), escríbelos codificados en
la URL (por ejemplo `@` → `%40`).

### 4. Compilar y levantar

```bash
docker compose build dashboard
docker compose up -d dashboard
docker compose ps dashboard           # debe quedar "healthy"
docker compose logs dashboard | tail  # "rol de solo lectura comprobado"
```

Al arrancar, el dashboard **comprueba el rol**: si puede escribir en alguna tabla de negocio, leer
las `oauth_*`, crear objetos o es superusuario, se niega a arrancar y el registro dice qué permiso
sobra. Tampoco arranca sin `DASHBOARD_DATABASE_URL`, sin un secreto de al menos 32 bytes o sin
`OWNER_PASSWORD_HASH`. Nunca usa el rol propietario como respaldo.

**Si la compilación no cabe en la memoria del homelab** (la etapa de Node necesita alrededor de
1 GB), compila la imagen en la PC y cópiala:

```bash
# En la PC (misma arquitectura que el homelab, normalmente x86_64)
docker build -f Dockerfile.dashboard -t puro-pockets-dashboard:latest .
docker save puro-pockets-dashboard:latest | ssh <usuario>@<homelab> docker load
# En el homelab: usar esa imagen sin volver a compilar
docker compose up -d --no-build dashboard
```

(`puro-pockets-dashboard` es el nombre que Compose da a la imagen del servicio, así que la usa tal
cual.)

### 5. Entrar por túnel SSH (local)

Con `DASHBOARD_BIND_IP=127.0.0.1`, desde **tu PC** (no desde el homelab), con el mismo comando con el
que entras al homelab más el túnel (`DASHBOARD_PORT` es el puerto del homelab, aquí 8081):

```powershell
ssh tostar@192.168.100.230 -N -L 8080:127.0.0.1:8081
```

La ventana se queda quieta (es el túnel abierto); abre `http://127.0.0.1:8080`. Funciona con
`DASHBOARD_COOKIE_SECURE=true` (el navegador trata `127.0.0.1` como seguro). Ctrl+C lo cierra.

### 6. Entrar desde cualquier lugar (Cloudflare + Access)

Dos capas: **Cloudflare Access** (solo tu correo, con un código de un solo uso) y después tu
contraseña. El dashboard comprueba él mismo el token de Access en cada petición que llega por
Cloudflare: si falta, venció o es de otra aplicación, responde 403 aunque el panel esté mal
configurado. Haz los pasos **en este orden** (Access antes que el nombre público):

1. **Equipo de Zero Trust.** En el panel de Cloudflare → Zero Trust → Settings, anota el *team
   domain*: `<equipo>.cloudflareaccess.com` (si es la primera vez, elige un nombre y el plan Free).
2. **Método de inicio de sesión.** Zero Trust → Settings → Authentication: deja activo *One-time PIN*.
3. **Aplicación de Access.** Zero Trust → Access → Applications → *Add an application* →
   *Self-hosted*:
   - Dominio: `dash.puropockets.space`. Duración de la sesión: 24 h.
   - Política: *Allow*, regla *Include → Emails* con **solo tu correo**.
   - Guarda y, en la pestaña *Overview* de la aplicación, copia el **Application Audience (AUD) Tag**.
4. **`.env` del homelab** (los tres juntos):
   ```bash
   DASHBOARD_PUBLIC_HOSTNAME=dash.puropockets.space
   CF_ACCESS_TEAM_DOMAIN=<equipo>.cloudflareaccess.com
   CF_ACCESS_AUD=<el AUD Tag>
   DASHBOARD_COOKIE_SECURE=true
   ```
   y `docker compose up -d dashboard`. El registro debe decir "Publicado por Cloudflare en
   dash.puropockets.space, con Cloudflare Access obligatorio".
5. **Nombre público del túnel.** Zero Trust → Networks → Tunnels → tu túnel → *Public hostname* →
   *Add*: subdominio `dash`, dominio `puropockets.space`, servicio **HTTP** `dashboard:8080` (el
   nombre del servicio de Compose y su puerto interno, no el 8081). No cambies el *HTTP Host Header*.
6. **Prueba:** abre `https://dash.puropockets.space` → Cloudflare te pide tu correo y el código →
   la pantalla «Qué dicha verte» → tu contraseña.

Comprobaciones:

- Desde otro navegador o en incógnito, con otro correo: Cloudflare no envía código o rechaza.
- `curl -s -o /dev/null -w "%{http_code}\n" https://dash.puropockets.space/api/summary` (sin pasar
  Access) → `302` hacia el inicio de sesión de Cloudflare, nunca datos.
- `https://mcp.puropockets.space/` sigue respondiendo 404.
- Nunca publiques el puerto del dashboard en `0.0.0.0` ni en una IP pública, y no uses `tailscale
  funnel` ni otro proxy sin Access.

Para quitar la publicación: borra el nombre público del túnel y vacía las tres variables.

Entra con la contraseña del propietario. La sesión dura 12 horas; «Salir» la cierra. Tras 5
contraseñas incorrectas desde la misma IP, el inicio de sesión se bloquea 15 minutos.

### 7. Instalarlo en el celular (Android y iPhone)

El dashboard es una **app web instalable (PWA)**: queda con su ícono en la pantalla de inicio y se
abre en pantalla completa, sin barra del navegador. Es la misma página de
`dash.puropockets.space`, con las mismas capas (Access y contraseña); no es una app de tienda, no
guarda datos en el teléfono y necesita internet. Requiere el paso 6 (entrar desde cualquier lugar).

- **Android (Chrome):** abre `https://dash.puropockets.space`, pasa Access y tu contraseña →
  menú ⋮ → **Instalar app** (o *Agregar a pantalla de inicio* → *Instalar*). Aparece «Pockets».
- **iPhone o iPad (Safari, iOS 16.4 o más reciente):** abre la misma dirección **en Safari**, pasa
  Access y tu contraseña → botón **Compartir** (cuadro con flecha) → **Agregar a pantalla de
  inicio** → *Agregar* (si aparece «Abrir como app web», déjalo activado). Se abre sin barra.
  La app instalada guarda sus cookies aparte de Safari: la primera vez vuelves a pasar Access y tu
  contraseña dentro de ella.

Cada vez que vence una capa se vuelve a pedir: Access según la duración de su sesión (24 h, paso 3;
se cambia en la aplicación de Access → *Session duration*) y la contraseña cada 12 horas. Al
actualizar el dashboard no hay que reinstalar: la app carga siempre la versión del servidor. Los
íconos salen de `web/public/` (`node scripts/generate-icons.mjs` los regenera si cambia el logo).

### Privacidad y seguridad

- El navegador guarda solo tu preferencia de tema; ningún dato financiero queda en el
  almacenamiento local ni en la URL (en la URL va solo el mes, `?month=2026-11`).
- Sin CDN, fuentes externas ni analíticas: la página no hace peticiones a otros sitios.
- Los registros del servicio no tienen montos, notas, descripciones ni nombres de metas.
- Rotar `DASHBOARD_SESSION_SECRET` cierra todas las sesiones abiertas.
- Por Cloudflare, el límite de intentos cuenta por la IP real del cliente (`CF-Connecting-IP`).
- Cloudflare ve el tráfico del dashboard (igual que el del MCP): lo aceptaste al publicarlo así.

### Desarrollo del frontend (en la PC)

```powershell
cd web
npm ci
npm run dev          # http://127.0.0.1:5173, /api va a la API local en 127.0.0.1:8080
npm run lint; npm run typecheck; npm test
npm run e2e          # Playwright + axe (primera vez: npx playwright install chromium)
```

Para la API local: `uv run python -m puro_pockets.api` con las variables `DASHBOARD_*` apuntando a
una base de desarrollo y un rol de solo lectura creado allí con el mismo script. En desarrollo, el
«Panel de desarrollo» y `?state=` simulan los estados de carga, vacío, error y mes cerrado; la
compilación de producción no los incluye.

## Notificaciones al celular (Web Push)

Avisos en el celular cuando se registra algo **sin ti** (gastos e ingresos de los avisos
bancarios), cuando un aviso necesita tu revisión, cuando una bolsa queda en negativo y cuando falta
el cierre del mes. Lo que registras con Claude no avisa, salvo que lo actives. Funciona con la app
instalada (sección 7 del Dashboard): Android con Chrome, y iPhone o iPad **instalados** con iOS 16.4
o más reciente. Detalle: [specs/013-notificaciones/spec.md](specs/013-notificaciones/spec.md).

> Antes de empezar en el homelab: [respaldo manual](#respaldo-manual-de-la-base). La migración
> solo agrega tablas.

### 1. Migración y roles (una vez, en el homelab)

```bash
docker compose up -d --build mcp
docker compose exec mcp alembic upgrade head          # 0010_notifications

# Permiso nuevo del dashboard (solo sobre push_subscriptions) y rol propio del notifier
for f in create_dashboard_role.sql create_notifier_role.sql; do
  docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    < scripts/$f
done
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\password puro_notifier"'
```

### 2. Claves VAPID (una vez)

```bash
docker compose run --rm --no-deps mcp python scripts/generate_vapid_keys.py
```

Imprime dos líneas: pégalas en el `.env` del homelab. La privada es secreta (no la compartas ni la
subas). Si algún día la cambias, cada celular tiene que volver a activar las notificaciones.

### 3. `.env` del homelab

```bash
NOTIFIER_DATABASE_URL=postgresql+psycopg://puro_notifier:<la contraseña del paso 1>@db:5432/<tu base>
PUSH_VAPID_PUBLIC_KEY=<del paso 2>
PUSH_VAPID_PRIVATE_KEY=<del paso 2>
# Opcionales
NOTIFY_SHOW_AMOUNTS=false        # true: montos y comercios en el texto (se ven con el celular bloqueado)
NOTIFY_MANUAL_MOVEMENTS=false    # true: avisar también lo que registras con Claude
```

Agrega `notifier` a `COMPOSE_PROFILES` (por ejemplo `tunnel,dashboard,notices,notifier`).

### 4. Levantar

```bash
docker compose up -d --build dashboard notifier
docker compose logs dashboard | grep -i notificaciones   # "Notificaciones al celular: disponibles"
docker compose logs notifier | tail                      # "Notifier: rol comprobado; ..."
docker compose ps notifier                               # debe quedar "healthy"
```

### 5. Activarlas en el celular

1. Abre la app **Pockets** instalada (en iPhone, **desde el ícono**, no desde Safari).
2. Toca la **campana** de arriba → **Activar** → permite las notificaciones.
3. En unos segundos llega «Notificaciones activadas»: la cadena completa funciona.

Para dejar de recibirlas: campana → **Desactivar** (o quita el permiso en los ajustes del
celular; el servidor borra la suscripción sola en el siguiente envío). Cada celular se activa por
separado (máximo 10).

**Si no llegan:** revisa `docker compose logs notifier` (dice «enviado», «omitido» o «fallido» por
evento, sin datos); comprueba que el celular no esté en modo «No molestar» y que Pockets tenga
permiso en los ajustes. En iPhone, la campana dice qué falta si la app no está instalada.

### Privacidad

- Google o Apple llevan el mensaje **cifrado**: no pueden leerlo, solo saben que llegó algo.
- Por defecto el texto es discreto («Gasto registrado (BAC) · G-245»): sin montos ni comercios.
- La base guarda solo la «dirección» de cada celular y una bandeja de eventos sin montos ni textos.
- Los registros de los servicios no tienen montos, comercios ni direcciones.

## Avisos bancarios (Hito 12)

Registro automático de compras de BAC y BN y de SINPE de BAC a partir de los correos de aviso
(constitución, sección 18, RN-60 a RN-74). Recorrido: filtro de Gmail → Cloudflare Email Routing →
Email Worker (`worker/avisos/`) → servicio `notices` → Postgres. Solo se registran avisos de una
cuenta o tarjeta asignada a una bolsa; lo demás queda "requiere atención" y se revisa con Claude.

### 1. Asignar cuentas y tarjetas (con Claude)

`manage_bank_sources` asigna los últimos 4 dígitos de una tarjeta o IBAN a una bolsa;
`manage_merchant_rules` asigna categoría (y bolsa, opcional) por comercio; `manage_salary_rule`
marca como "posible salario" los créditos que lo parecen. `list_bank_notices` y
`resolve_bank_notice` revisan lo pendiente; `get_summary` y el dashboard lo avisan.

### 2. Crear el rol `pp_notices` (una vez, en el homelab, tras migrar a `0009`)

```sh
docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    < scripts/create_notices_role.sql
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\password pp_notices"'
```

Vuelve a ejecutar también `scripts/create_dashboard_role.sql`: ahora da `SELECT` sobre
`bank_notices` para las alertas del dashboard (sin él, el dashboard funciona pero sin esa alerta).

### 3. `.env` del homelab y arranque (apagado)

```sh
NOTICES_DATABASE_URL=postgresql+psycopg://pp_notices:<contraseña>@db:5432/puro_pockets
BANK_NOTICES_ENABLED=false
NOTICES_HMAC_SECRET=<python -c "import secrets; print(secrets.token_urlsafe(48))">
NOTICES_CF_ACCESS_AUD=<AUD de la aplicación de Access de avisos>
COMPOSE_PROFILES=tunnel,dashboard,notices
```

`docker compose up -d --build notices`. El servicio comprueba su rol al arrancar (sale con código 2
si tiene permisos de más) y, apagado, responde 503 a todo correo.

### 4. Cloudflare y Gmail

Sigue [worker/avisos/README.md](worker/avisos/README.md): nombre público `avisos.<dominio>` →
`http://notices:8090` con Access (service token), secretos del Worker, bandeja de respaldo
verificada, regla de Email Routing y un filtro de reenvío **en cada cuenta de Gmail** que recibe
avisos. Luego `BANK_NOTICES_ENABLED=true` y `docker compose up -d notices`.

### 5. Comprobar

Un aviso real debe aparecer en `list_bank_notices` (registrado o con su motivo). En los registros
solo verás `Aviso N-n: banco=… tipo=… estado=… motivo=…` y `No auténtico: motivo=… total=n`. Lo que
el servicio no aceptó llega a la bandeja de respaldo.

## Estructura

```text
src/puro_pockets/
├── config.py      # configuración desde variables de entorno
├── domain/        # reglas puras (sin MCP ni base de datos)
├── services/      # casos de uso
├── db/            # conexión a la base (SQLAlchemy + psycopg 3)
├── mcp/           # servidor MCP y tools
├── api/           # API de solo lectura del dashboard (FastAPI, Hito 10)
└── notices/       # entrada de avisos bancarios (FastAPI, Hito 12)
web/               # frontend del dashboard (React + Vite)
worker/avisos/     # Email Worker de Cloudflare (Hito 12)
migrations/        # Alembic
tests/unit/        # pruebas unitarias
tests/integration/ # pruebas con los servicios levantados (base temporal pp_test_*)
tests/synthetic.py # datos sintéticos del invariante de integridad
scripts/ping.py    # cliente de prueba
scripts/create_dashboard_role.sql  # rol de solo lectura del dashboard (sin contraseñas)
scripts/create_notices_role.sql    # rol del servicio de avisos (sin contraseñas)
```

## Actualizar el SDK de MCP

La versión del SDK está fijada (`mcp==2.3.0`). Actualizarla es una decisión deliberada: sigue el
procedimiento "Actualizar el SDK de MCP" de [docs/plan-tecnico.md](docs/plan-tecnico.md).

## Problemas frecuentes

- **El puerto 5432 u 8000 ya está en uso:** `docker compose up` falla con un mensaje de puerto
  ocupado. Cierra el programa que lo usa o cambia `POSTGRES_PORT` / `MCP_PORT` en `.env` (y el puerto
  de `DATABASE_URL`).
- **Falta una variable en `.env`:** Docker Compose indica cuál (por ejemplo, `Falta POSTGRES_PASSWORD
  en .env`).
- **Conexiones lentas desde el equipo:** usa `127.0.0.1` y no `localhost` en `DATABASE_URL`.
- **"Client ID … not found" para un cliente que sí existe, o fallos intermitentes del conector:**
  el túnel está corriendo en **dos máquinas a la vez** (por ejemplo, el homelab y tu equipo de
  desarrollo con el mismo `CF_TUNNEL_TOKEN`). Cloudflare reparte las peticiones entre ambas réplicas,
  cada una con su propia base de datos: el registro cae en una y `/authorize` en la otra. Comprueba
  que en Cloudflare (Tunnels → `puro-pockets` → Connectors) haya un solo conector, y en el equipo de
  desarrollo detén el túnel con `docker compose stop cloudflared` y deja `CF_TUNNEL_TOKEN` y
  `COMPOSE_PROFILES` vacíos. El registro `Cliente no encontrado en esta base` aparece en la máquina
  que recibió la petición.
- **`ping` responde `database: error` después de cambiar la contraseña en `.env`:** Postgres solo
  aplica `POSTGRES_PASSWORD` la primera vez, cuando el volumen está vacío. Si cambias la contraseña
  después, la base conserva la anterior. En desarrollo, sin datos que conservar, borra el volumen y
  vuelve a levantar: `docker compose down -v` y `docker compose up -d --build` (luego aplica las
  migraciones). El volumen se llama `puro-pockets_pgdata` y lo comparten todas las copias del
  repositorio en el mismo equipo.
