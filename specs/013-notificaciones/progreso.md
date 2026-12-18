# Progreso: notificaciones al celular

- [x] Spec y plan (`spec.md`) con autorrevisión
- [x] Migración `0010_notifications` (tablas, disparadores, downgrade protegido)
- [x] Dominio: validación de suscripciones y textos
- [x] Emisor Web Push (cifrado RFC 8291, VAPID, envío)
- [x] Notifier: procesador, configuración, rol, punto de entrada, Compose
- [x] Dashboard: endpoints `/api/push*`, rol con excepción, configuración
- [x] Frontend: `sw.js`, `push.ts`, campana, navegación por `#`, `check-bundle`
- [x] Scripts: rol del notifier, GRANT del dashboard, generador de claves, `.env.example`
- [x] Pruebas unitarias (Python y Vitest)
- [x] Pruebas de integración con Postgres (117/118; la que falla es el interbloqueo intermitente previo del Hito 8)
- [x] Documentación: plan técnico, README, HITOS
- [ ] Prueba en celulares reales (propietario)
