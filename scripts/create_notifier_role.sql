-- Rol PROPIO del servicio de notificaciones al celular (`notifier`) de Puro Pockets.
--
-- Crea (o deja al día) el rol `puro_notifier`: puede leer las tablas de negocio (para armar cada
-- mensaje y saber si una bolsa quedó en negativo) y escribir SOLO en sus dos tablas: la bandeja de
-- salida (`notification_outbox`: marcar enviado, anotar el cierre pendiente) y las suscripciones
-- (`push_subscriptions`: bienvenida, fallos, borrar las vencidas). No puede escribir en ninguna
-- tabla de dinero, no puede crear objetos y NO puede leer las tablas oauth_*. El servicio comprueba
-- todo esto al arrancar y se niega a empezar si el rol tiene más (o le falta algo).
--
-- Requiere la migración 0010_notifications. Este archivo NO contiene contraseñas. Después de
-- ejecutarlo, fija la del rol tú mismo:
--     \password puro_notifier
--
-- Uso (en el homelab, con la base levantada; se conecta con el rol propietario):
--     docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--         < scripts/create_notifier_role.sql
--     docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\password puro_notifier"'
--
-- Es idempotente: se puede volver a ejecutar (por ejemplo, tras una migración que agregue una
-- tabla de negocio nueva, que entonces se agrega a la lista de GRANT SELECT de abajo).

BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'puro_notifier') THEN
        CREATE ROLE puro_notifier LOGIN;
    END IF;
END
$$;

ALTER ROLE puro_notifier
    LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;

DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO puro_notifier', current_database());
END
$$;

-- Empezar de cero
REVOKE ALL ON SCHEMA public FROM puro_notifier;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM puro_notifier;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM puro_notifier;
GRANT USAGE ON SCHEMA public TO puro_notifier;

-- Lectura de las tablas de negocio (las mismas que lee el dashboard)
GRANT SELECT ON
    pockets,
    savings_goals,
    categories,
    budget_month_allocations,
    incomes,
    income_allocations,
    expenses,
    recurring_expenses,
    recurring_expense_amounts,
    transfers,
    month_closures,
    closure_adjustments,
    bank_notices
TO puro_notifier;

-- Sus dos tablas. La columna id de la bandeja es identidad: no hace falta permiso de secuencia.
GRANT SELECT, INSERT, UPDATE ON notification_outbox TO puro_notifier;
GRANT SELECT, UPDATE, DELETE ON push_subscriptions TO puro_notifier;

COMMIT;
