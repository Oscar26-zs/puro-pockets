import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import { NotificationsMenu } from "@/components/shell"
import { labels } from "@/lib/labels"
import { keyBytes } from "@/lib/push"
import { screenFromHash } from "@/lib/theme"

const PUBLIC_KEY = "BAAB" + "A".repeat(83) // 65 bytes en base64url
const ENDPOINT = "https://fcm.googleapis.com/fcm/send/celular-1"

type Calls = { path: string; body: unknown }[]

function stubFetch(config: { available: boolean; public_key: string | null }, subscribeStatus = 204) {
  const calls: Calls = []
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname
      calls.push({ path, body: init?.body ? JSON.parse(String(init.body)) : undefined })
      if (path === "/api/push") return new Response(JSON.stringify(config), { status: 200 })
      if (path === "/api/push/status") return new Response(JSON.stringify({ subscribed: false }), { status: 200 })
      if (path === "/api/push/subscribe") {
        return subscribeStatus === 204
          ? new Response(null, { status: 204 })
          : new Response(JSON.stringify({ detail: "x" }), { status: subscribeStatus })
      }
      return new Response(null, { status: 204 })
    }),
  )
  return calls
}

/** Navegador con Web Push simulado. */
function stubPushBrowser(permission: NotificationPermission = "granted") {
  let current: PushSubscription | null = null
  const subscribe = vi.fn(async (options: PushSubscriptionOptionsInit) => {
    current = {
      endpoint: ENDPOINT,
      options: { applicationServerKey: options.applicationServerKey, userVisibleOnly: true },
      toJSON: () => ({ endpoint: ENDPOINT, keys: { p256dh: "clave-p256dh", auth: "clave-auth" } }),
      unsubscribe: vi.fn(async () => {
        current = null
        return true
      }),
    } as unknown as PushSubscription
    return current
  })
  const registration = { pushManager: { getSubscription: async () => current, subscribe } }
  vi.stubGlobal("PushManager", function PushManager() {})
  vi.stubGlobal("Notification", { permission: "default", requestPermission: vi.fn(async () => permission) })
  Object.defineProperty(navigator, "serviceWorker", {
    configurable: true,
    value: {
      getRegistration: vi.fn(async () => (current || subscribe.mock.calls.length ? registration : undefined)),
      register: vi.fn(async () => registration),
      ready: Promise.resolve(registration),
    },
  })
  return { subscribe }
}

afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(navigator, "serviceWorker")
})

describe("notificaciones al celular", () => {
  it("la clave pública se convierte a bytes", () => {
    const bytes = keyBytes(PUBLIC_KEY)
    expect(bytes).toHaveLength(65)
    expect(bytes[0]).toBe(4)
  })

  it("sin notificaciones en el servidor no aparece la campana", async () => {
    const calls = stubFetch({ available: false, public_key: null })
    const { container } = render(<NotificationsMenu />)
    await waitFor(() => expect(calls.some((c) => c.path === "/api/push")).toBe(true))
    expect(container).toBeEmptyDOMElement()
  })

  it("en iPhone sin instalar explica que primero hay que instalar la app", async () => {
    stubFetch({ available: true, public_key: PUBLIC_KEY })
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)")
    render(<NotificationsMenu />)
    await userEvent.click(await screen.findByRole("button", { name: /Notificaciones/ }))
    expect(screen.getByText(labels.push.installFirst)).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: labels.push.enable })).not.toBeInTheDocument()
  })

  it("activar pide permiso, suscribe con la clave del servidor y la guarda", async () => {
    const calls = stubFetch({ available: true, public_key: PUBLIC_KEY })
    const { subscribe } = stubPushBrowser("granted")
    render(<NotificationsMenu />)
    await userEvent.click(await screen.findByRole("button", { name: "Notificaciones: desactivadas" }))
    await userEvent.click(screen.getByRole("button", { name: labels.push.enable }))
    await screen.findByRole("button", { name: "Notificaciones: activadas" })
    expect(subscribe).toHaveBeenCalledTimes(1)
    const options = subscribe.mock.calls[0]![0]
    expect(options.userVisibleOnly).toBe(true)
    expect(Array.from(options.applicationServerKey as Uint8Array)).toEqual(Array.from(keyBytes(PUBLIC_KEY)))
    expect(calls.find((c) => c.path === "/api/push/subscribe")?.body).toEqual({
      endpoint: ENDPOINT,
      keys: { p256dh: "clave-p256dh", auth: "clave-auth" },
    })
    expect(Object.keys(window.localStorage)).not.toContain("push")
  })

  it("si el permiso se niega, lo explica y no suscribe", async () => {
    stubFetch({ available: true, public_key: PUBLIC_KEY })
    const { subscribe } = stubPushBrowser("denied")
    render(<NotificationsMenu />)
    await userEvent.click(await screen.findByRole("button", { name: /Notificaciones/ }))
    await userEvent.click(screen.getByRole("button", { name: labels.push.enable }))
    expect(await screen.findByText(labels.push.denied)).toBeInTheDocument()
    expect(subscribe).not.toHaveBeenCalled()
  })

  it("con el máximo de celulares muestra el aviso", async () => {
    stubFetch({ available: true, public_key: PUBLIC_KEY }, 409)
    stubPushBrowser("granted")
    render(<NotificationsMenu />)
    await userEvent.click(await screen.findByRole("button", { name: /Notificaciones/ }))
    await userEvent.click(screen.getByRole("button", { name: labels.push.enable }))
    expect(await screen.findByRole("alert")).toHaveTextContent(labels.push.full)
  })

  it("tocar la notificación abre la pantalla y el # no queda en la URL", () => {
    window.history.replaceState(null, "", "/?month=2026-11#bolsas")
    expect(screenFromHash()).toBe("Bolsas")
    expect(window.location.hash).toBe("")
    expect(window.location.search).toBe("?month=2026-11")
    window.history.replaceState(null, "", "/#movimientos")
    expect(screenFromHash()).toBe("Movimientos")
    window.history.replaceState(null, "", "/#otra")
    expect(screenFromHash()).toBe("Resumen")
    window.history.replaceState(null, "", "/")
  })
})
