# Email Worker de avisos bancarios (Hito 12, etapa B)

Recibe por Cloudflare Email Routing los avisos que Gmail reenvía y los entrega, sin tocarlos, al
servicio `notices` del homelab (`POST /inbound`). El servicio verifica todo (Access, HMAC, remitente,
DKIM del banco). El Worker no decide nada ni registra datos del correo.

## Puesta en marcha

1. **Servicio `notices`** en el homelab, apagado al principio (`BANK_NOTICES_ENABLED=false`), con su
   rol propio (`scripts/create_notices_role.sql`). Ver README raíz, sección "Avisos bancarios".
2. **Nombre público** (p. ej. `avisos.<tu-dominio>`) en el túnel de Cloudflare → `http://notices:8090`.
3. **Cloudflare Access**: aplicación para ese nombre con una política **Service Auth** y un service
   token nuevo. Copia el AUD de la aplicación a `NOTICES_CF_ACCESS_AUD`.
4. **Secretos del Worker** (desde esta carpeta):

   ```sh
   npx wrangler secret put NOTICES_HMAC_SECRET      # el mismo valor que en el homelab
   npx wrangler secret put CF_ACCESS_CLIENT_ID
   npx wrangler secret put CF_ACCESS_CLIENT_SECRET
   npx wrangler secret put BACKUP_TO                # tu bandeja de respaldo verificada
   ```

5. En Email Routing → Destination addresses, verifica tu bandeja de respaldo (p. ej. tu Gmail
   personal). Ajusta `NOTICES_URL` en `wrangler.toml` y despliega:
   `npx wrangler deploy`.
6. **Email Routing**: una dirección (p. ej. `avisos@<tu-dominio>`) con acción "Send to a Worker" →
   `puro-pockets-avisos`.
7. **Gmail** (en cada cuenta que recibe avisos): agrega la dirección como reenvío. Gmail manda un
   código de confirmación, que el Worker pasa a la bandeja de respaldo. Luego crea un filtro que
   reenvíe solo los avisos:
   - BAC: **De** `notificaciones@baccredomatic.cr OR notificacionbac@baccredomatic.cr` (SINPE y
     compras).
   - BN: **De** `bncontacto@bncr.fi.cr` y **Asunto** `Voucher Digital` (esa dirección también manda
     promociones y alertas, que quedarían como "formato no reconocido").
8. Enciende el servicio (`BANK_NOTICES_ENABLED=true`) y prueba con un aviso real: debe aparecer en
   `list_bank_notices`.

## Respuestas del servicio

| HTTP | Significado | El Worker |
| --- | --- | --- |
| 200 | Registrado, requiere atención o duplicado | listo |
| 401 / 403 | Firma HMAC o Access mal configurados | reenvía a `BACKUP_TO`; revisa los secretos |
| 413 / 422 | Demasiado grande o no auténtico (remitente, DKIM, DNS caído) | reenvía a `BACKUP_TO` |
| 503 / 5xx / sin respuesta | Apagado, base caída o túnel caído | reenvía a `BACKUP_TO` |

Lo que llega a la bandeja de respaldo **no** se registró: regístralo a mano con Claude si era un
aviso real (o reenvíalo con el filtro cuando el servicio vuelva; la llave única evita duplicados).
