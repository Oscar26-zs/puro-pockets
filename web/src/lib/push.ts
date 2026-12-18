// Notificaciones al celular (Web Push). El service worker (public/sw.js) solo muestra los mensajes;
// aquí se pide el permiso, se crea la suscripción del navegador y se guarda en el servidor.
// Nada se guarda en localStorage: el estado sale del navegador (PushManager) y del servidor.
import { ApiError } from "./api"

export type PushState =
  | "hidden" // el servidor no tiene notificaciones configuradas: no se muestra nada
  | "unsupported" // el navegador no las admite
  | "install-first" // iPhone/iPad sin instalar: Safari solo las da a la app de la pantalla de inicio
  | "denied" // el permiso está bloqueado
  | "off"
  | "on"

interface PushConfig {
  available: boolean
  public_key: string | null
}

const SW_URL = "/sw.js"

async function post(path: string, body: unknown): Promise<Response> {
  const response = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    let detail = ""
    try {
      detail = ((await response.json()) as { detail?: string }).detail ?? ""
    } catch {
      detail = ""
    }
    throw new ApiError(response.status, detail)
  }
  return response
}

export function supported(): boolean {
  return (
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  )
}

/** iPhone o iPad (también el iPad que se presenta como Mac). */
export function isAppleMobile(): boolean {
  const ua = navigator.userAgent
  return /iPhone|iPad|iPod/.test(ua) || (ua.includes("Macintosh") && navigator.maxTouchPoints > 1)
}

export function isStandalone(): boolean {
  const media = typeof window.matchMedia === "function" && window.matchMedia("(display-mode: standalone)").matches
  return media || (navigator as Navigator & { standalone?: boolean }).standalone === true
}

/** Clave pública VAPID (base64url) → bytes para applicationServerKey. */
export function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const padded = (base64url + "=".repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/")
  const raw = atob(padded)
  const bytes = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
  return bytes
}

export async function loadConfig(): Promise<PushConfig> {
  const response = await fetch("/api/push", { credentials: "same-origin", cache: "no-store" })
  if (!response.ok) return { available: false, public_key: null }
  return (await response.json()) as PushConfig
}

async function registration(): Promise<ServiceWorkerRegistration> {
  const existing = await navigator.serviceWorker.getRegistration("/")
  return existing ?? navigator.serviceWorker.register(SW_URL, { scope: "/" })
}

/** Estado actual en este celular. */
export async function currentState(config: PushConfig): Promise<PushState> {
  if (!config.available || !config.public_key) return "hidden"
  if (!supported()) return isAppleMobile() && !isStandalone() ? "install-first" : "unsupported"
  if (Notification.permission === "denied") return "denied"
  const reg = await navigator.serviceWorker.getRegistration("/")
  const subscription = reg ? await reg.pushManager.getSubscription() : null
  if (!subscription) return "off"
  try {
    const status = (await (await post("/api/push/status", { endpoint: subscription.endpoint })).json()) as {
      subscribed: boolean
    }
    return status.subscribed ? "on" : "off"
  } catch {
    return "off"
  }
}

/** Pide permiso (debe llamarse desde un toque del usuario: lo exige Safari) y suscribe. */
export async function enable(config: PushConfig): Promise<PushState> {
  if (!config.public_key) return "hidden"
  const permission = await Notification.requestPermission()
  if (permission === "denied") return "denied"
  if (permission !== "granted") return "off"
  const reg = await registration()
  await navigator.serviceWorker.ready
  let subscription = await reg.pushManager.getSubscription()
  if (subscription && !sameKey(subscription, config.public_key)) {
    await subscription.unsubscribe() // la clave del servidor cambió: hay que suscribirse de nuevo
    subscription = null
  }
  subscription ??= await reg.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: keyBytes(config.public_key),
  })
  const json = subscription.toJSON()
  await post("/api/push/subscribe", {
    endpoint: subscription.endpoint,
    keys: { p256dh: json.keys?.p256dh ?? "", auth: json.keys?.auth ?? "" },
  })
  return "on"
}

export async function disable(): Promise<PushState> {
  const reg = await navigator.serviceWorker.getRegistration("/")
  const subscription = reg ? await reg.pushManager.getSubscription() : null
  if (subscription) {
    try {
      await post("/api/push/unsubscribe", { endpoint: subscription.endpoint })
    } finally {
      await subscription.unsubscribe()
    }
  }
  return "off"
}

function sameKey(subscription: PushSubscription, publicKey: string): boolean {
  const current = subscription.options.applicationServerKey
  if (!current) return true
  const expected = keyBytes(publicKey)
  const actual = new Uint8Array(current)
  return actual.length === expected.length && actual.every((b, i) => b === expected[i])
}
