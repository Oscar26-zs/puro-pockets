import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import { PuroDashboard } from "@/components/puro-dashboard"
import "@/styles/globals.css"

// Service worker de las notificaciones (solo push, sin caché). Se registra si el navegador lo
// admite; mantenerlo registrado permite recibir avisos con la app cerrada.
if ("serviceWorker" in navigator && import.meta.env.PROD) {
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => undefined)
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <PuroDashboard />
  </StrictMode>,
)
