-- Rol PROPIO del servicio de avisos bancarios de Puro Pockets (Hito 12, etapa B).
--
-- Crea (o deja al día) el rol `pp_notices`: puede leer lo que necesita para decidir (bolsas,
-- categorías, cierres, fuentes, reglas, movimientos) e INSERTAR solo avisos, gastos, ingresos y la
-- clave de operación de cada uno. No puede modificar ni borrar nada, no puede crear objetos y NO
-- puede leer las tablas oauth_* (tokens y clientes del MCP). El servicio comprueba todo esto al
-- arrancar y se niega a servir si el rol tiene más (o le falta algo).
--
-- Requiere la migración 0009_bank_notices. Este archivo NO contiene contraseñas. Después de
-- ejecutarlo, fija la del rol tú mismo:
--     \password pp_notices
--
-- Uso (en el homelab, con la base levantada; se conecta con el rol propietario):
--     docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--         < scripts/create_notices_role.sql
--     docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\password pp_notices"'
--
-- Es idempotente: se puede volver a ejecutar.

BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pp_notices') THEN
        CREATE ROLE pp_notices LOGIN;
    END IF;
END
$$;

ALTER ROLE pp_notices
    LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;

DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO pp_notices', current_database());
END
$$;

-- Empezar de cero
REVOKE ALL ON SCHEMA public FROM pp_notices;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM pp_notices;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM pp_notices;
GRANT USAGE ON SCHEMA public TO pp_notices;

-- Lectura de lo que usa la decisión de un aviso (RN-61 a RN-72)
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
    bank_sources,
    bank_merchant_rules,
    bank_salary_rule,
    bank_notices
TO pp_notices;

-- Escritura: solo agregar (las columnas de id son IDENTITY: no hace falta permiso de secuencia)
GRANT INSERT ON bank_notices, expenses, incomes, idempotency_keys TO pp_notices;

COMMIT;
