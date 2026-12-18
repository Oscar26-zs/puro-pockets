// Service worker de Puro Pockets: SOLO notificaciones al celular (Web Push).
//
// - No intercepta peticiones (sin manejador de red) ni guarda nada en caché: los datos siempre
//   vienen del servidor y nada financiero queda en el teléfono (Cache-Control: no-store).
// - "push": el celular lo despierta cuando llega un mensaje (ya descifrado por el navegador) y
//   muestra la notificación. Toda notificación recibida se muestra (lo exigen Chrome y Safari).
// - "notificationclick": abre Pockets (o enfoca la ventana abierta) en la pantalla del mensaje.

self.addEventListener("install", () => {
  self.skipWaiting()
})

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim())
})

const SCREENS = new Set(["/", "/#movimientos", "/#bolsas"])

self.addEventListener("push", (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = {}
  }
  const title = typeof data.title === "string" && data.title ? data.title : "Puro Pockets"
  const url = SCREENS.has(data.url) ? data.url : "/"
  const options = {
    body: typeof data.body === "string" ? data.body : "",
    icon: "/icon-192.png",
    badge: "/icon-192.png",
    lang: "es-CR",
    data: { url },
  }
  if (typeof data.tag === "string" && data.tag) options.tag = data.tag
  event.waitUntil(self.registration.showNotification(title, options))
})

self.addEventListener("notificationclick", (event) => {
  event.notification.close()
  const url = SCREENS.has(event.notification.data?.url) ? event.notification.data.url : "/"
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true })
      for (const client of windows) {
        if (new URL(client.url).origin === self.location.origin) {
          await client.focus()
          if ("navigate" in client) await client.navigate(url)
          return
        }
      }
      await self.clients.openWindow(url)
    })(),
  )
})
