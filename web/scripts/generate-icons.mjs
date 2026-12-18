// Genera los íconos PNG de la app instalable (PWA) a partir de la billetera de public/favicon.svg.
// Se corre a mano solo si cambia el logo: `node scripts/generate-icons.mjs`. Los PNG resultantes se
// guardan en public/ y van al repositorio; la compilación normal no ejecuta este script.
//
// - icon-192.png, icon-512.png: propósito "any", cuadro verde de esquinas redondeadas, fondo transparente.
// - icon-maskable-512.png: propósito "maskable" (Android recorta la forma), cuadro completo y el dibujo
//   dentro de la zona segura (círculo del 80 %).
// - apple-touch-icon.png (180): iOS no admite transparencia y redondea las esquinas por su cuenta.
import { chromium } from "@playwright/test"
import { fileURLToPath } from "node:url"

const GREEN = "#0f7a4f"
const WALLET = [
  "M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1",
  "M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4",
]

/** SVG cuadrado de `size` px; `radius` es la fracción del lado para las esquinas; `art` la fracción que ocupa la billetera. */
function svg(size, { radius, art }) {
  const scale = (size * art) / 24
  const offset = (size - size * art) / 2
  const paths = WALLET.map((d) => `<path d="${d}"/>`).join("")
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
  <rect width="${size}" height="${size}" rx="${size * radius}" fill="${GREEN}"/>
  <g transform="translate(${offset} ${offset}) scale(${scale})" fill="none" stroke="#ffffff" stroke-width="2"
     stroke-linecap="round" stroke-linejoin="round">${paths}</g>
</svg>`
}

const ICONS = [
  { file: "icon-192.png", size: 192, radius: 0.22, art: 0.58, transparent: true },
  { file: "icon-512.png", size: 512, radius: 0.22, art: 0.58, transparent: true },
  { file: "icon-maskable-512.png", size: 512, radius: 0, art: 0.46, transparent: false },
  { file: "apple-touch-icon.png", size: 180, radius: 0, art: 0.56, transparent: false },
]

const publicDir = fileURLToPath(new URL("../public/", import.meta.url))
const browser = await chromium.launch()
try {
  const page = await browser.newPage({ deviceScaleFactor: 1 })
  for (const icon of ICONS) {
    await page.setViewportSize({ width: icon.size, height: icon.size })
    await page.setContent(
      `<!doctype html><html><body style="margin:0;background:transparent">${svg(icon.size, icon)}</body></html>`,
    )
    await page.locator("svg").screenshot({ path: publicDir + icon.file, omitBackground: icon.transparent })
    console.log(`generate-icons: ${icon.file} (${icon.size}×${icon.size})`)
  }
} finally {
  await browser.close()
}
