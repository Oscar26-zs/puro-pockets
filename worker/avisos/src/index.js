// Email Worker de Puro Pockets (Hito 12, etapa B): entrega los avisos bancarios al servicio
// `notices` del homelab. No lee ni guarda el contenido: solo lo reenvía tal cual (bytes crudos),
// con dos llaves:
//   1. Service token de Cloudflare Access (CF-Access-Client-Id / CF-Access-Client-Secret).
//   2. Firma HMAC-SHA256 de "<marca de tiempo>." + correo, con NOTICES_HMAC_SECRET.
// El servicio verifica además el DKIM del banco; el Worker no decide nada.
//
// Si el servicio no responde 2xx (o no responde), el correo se reenvía a la bandeja de respaldo
// BACKUP_TO (dirección verificada en Email Routing): ningún aviso se pierde en silencio.
//
// Secretos (wrangler secret put …): NOTICES_HMAC_SECRET, CF_ACCESS_CLIENT_ID,
// CF_ACCESS_CLIENT_SECRET, BACKUP_TO. Variable (wrangler.toml): NOTICES_URL.
//
// Nunca registra montos, comercios, conceptos ni direcciones: solo el estado HTTP.

const MAX_BYTES = 1_000_000;
// Confirmación del reenvío de Gmail: va a la bandeja de respaldo, donde el propietario ve el código
const GMAIL_FORWARDING = "forwarding-noreply@google.com";

function hex(buffer) {
  return [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function signRequest(secret, timestamp, body) {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const prefix = new TextEncoder().encode(`${timestamp}.`);
  const data = new Uint8Array(prefix.length + body.byteLength);
  data.set(prefix, 0);
  data.set(new Uint8Array(body), prefix.length);
  return hex(await crypto.subtle.sign("HMAC", key, data));
}

async function deliver(body, env) {
  const timestamp = Math.floor(Date.now() / 1000).toString();
  const signature = await signRequest(env.NOTICES_HMAC_SECRET, timestamp, body);
  const response = await fetch(env.NOTICES_URL, {
    method: "POST",
    // Sin seguir redirecciones: Access mal configurado redirige a su página de inicio de sesión
    // (que responde 200) y eso no es una entrega
    redirect: "manual",
    headers: {
      "content-type": "message/rfc822",
      "CF-Access-Client-Id": env.CF_ACCESS_CLIENT_ID,
      "CF-Access-Client-Secret": env.CF_ACCESS_CLIENT_SECRET,
      "x-pp-timestamp": timestamp,
      "x-pp-signature": signature,
    },
    body,
  });
  if (response.status < 200 || response.status >= 300) {
    // El servicio responde {"detail": "rechazado: <motivo>"} sin datos del correo. Si no es JSON,
    // la respuesta vino de Cloudflare (Access o el túnel), no del servicio.
    const type = response.headers.get("content-type") || "";
    let detail = "respuesta de Cloudflare (no llegó al servicio)";
    if (type.includes("application/json")) {
      try {
        detail = String((await response.json()).detail || "").slice(0, 80);
      } catch {
        detail = "JSON ilegible";
      }
    }
    console.log(`Motivo: ${detail}`);
  }
  return response.status;
}

const REQUIRED = ["NOTICES_URL", "NOTICES_HMAC_SECRET", "CF_ACCESS_CLIENT_ID", "CF_ACCESS_CLIENT_SECRET", "BACKUP_TO"];

export default {
  async email(message, env) {
    // Solo los NOMBRES de lo que falta, nunca valores
    const missing = REQUIRED.filter((name) => !env[name]);
    if (missing.length) {
      throw new Error(`Faltan secretos o variables del Worker: ${missing.join(", ")}`);
    }
    if ((message.from || "").toLowerCase() === GMAIL_FORWARDING) {
      await message.forward(env.BACKUP_TO);
      return;
    }
    if (message.rawSize > MAX_BYTES) {
      console.log("Correo demasiado grande: a la bandeja de respaldo");
      await message.forward(env.BACKUP_TO);
      return;
    }
    let status = 0;
    try {
      const body = await new Response(message.raw).arrayBuffer();
      status = await deliver(body, env);
    } catch (error) {
      console.log(`Servicio de avisos inalcanzable: ${error.name}`);
    }
    console.log(`Servicio de avisos: HTTP ${status}`);
    if (status < 200 || status >= 300) {
      // 401/403 (secretos), 413/422 (no auténtico), 503 (apagado), 5xx o sin respuesta
      await message.forward(env.BACKUP_TO);
    }
  },
};
