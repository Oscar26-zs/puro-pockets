// Comprueba que la compilación de producción no incluye datos de ejemplo ni referencias a otros orígenes (CDN, fuentes, analíticas). Corre después de `vite build`.
import { readdirSync, readFileSync, statSync } from "node:fs"
import { join } from "node:path"

const dist = new URL("../dist/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")
const files = []
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) walk(path)
    else if (/\.(js|css|html)$/.test(name)) files.push(path)
  }
}
walk(dist)

const forbidden = [
  "Suscripción de video", // marcador de los fixtures
  "Salida con amigos",
  "Fondo de emergencia",
  "fonts.googleapis.com",
  "fonts.gstatic.com",
  "googletagmanager",
  "google-analytics",
  "cdn.jsdelivr.net",
  "unpkg.com",
]
const problems = []
for (const file of files) {
  const text = readFileSync(file, "utf8")
  for (const needle of forbidden) {
    if (text.includes(needle)) problems.push(`${file}: contiene «${needle}»`)
  }
  for (const match of text.matchAll(/(?:src|href)=["'](https?:)?\/\/[^"']+/g)) {
    problems.push(`${file}: recurso de otro origen ${match[0]}`)
  }
}
if (files.length === 0) problems.push("dist/ está vacío: corre vite build primero")

// App instalable (PWA): el manifiesto, sus íconos y el de iPhone deben estar, y solo del mismo origen
const exists = (name) => {
  try {
    return statSync(join(dist, name)).isFile()
  } catch {
    return false
  }
}
const html = files.find((file) => file.endsWith("index.html"))
if (!html || !readFileSync(html, "utf8").includes('rel="manifest"')) {
  problems.push("index.html no enlaza el manifiesto")
}
if (!exists("apple-touch-icon.png")) problems.push("falta apple-touch-icon.png")
if (!exists("manifest.webmanifest")) {
  problems.push("falta manifest.webmanifest")
} else {
  const manifest = JSON.parse(readFileSync(join(dist, "manifest.webmanifest"), "utf8"))
  const sizes = new Set()
  for (const icon of manifest.icons ?? []) {
    if (!icon.src.startsWith("/") || icon.src.startsWith("//")) {
      problems.push(`manifest: ícono de otro origen ${icon.src}`)
    } else if (!exists(icon.src.slice(1))) {
      problems.push(`manifest: falta el ícono ${icon.src}`)
    }
    sizes.add(icon.sizes)
  }
  for (const size of ["192x192", "512x512"]) {
    if (!sizes.has(size)) problems.push(`manifest: falta un ícono de ${size} (requisito para instalar)`)
  }
  if (manifest.display !== "standalone") problems.push("manifest: display debe ser standalone")
}

// Service worker: solo notificaciones. Nunca intercepta peticiones ni guarda nada en caché
if (!exists("sw.js")) {
  problems.push("falta sw.js (notificaciones)")
} else {
  const sw = readFileSync(join(dist, "sw.js"), "utf8")
  for (const needle of ['"fetch"', "'fetch'", "caches.", "importScripts", "localStorage", "indexedDB"]) {
    if (sw.includes(needle)) problems.push(`sw.js: no debe usar ${needle} (solo notificaciones, sin caché)`)
  }
  if (!sw.includes('"push"')) problems.push("sw.js: falta el manejador de push")
}
if (problems.length) {
  console.error(problems.join("\n"))
  process.exit(1)
}
console.log(`check-bundle: ${files.length} archivos sin datos de ejemplo ni otros orígenes`)
