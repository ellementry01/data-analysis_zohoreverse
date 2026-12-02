-- =============================================================================
-- 995  Schema 2.31 (2 Dec 2026): database roles, grants and ownership in code (security review S7).
--  * Until now the grants existed only in the live database (set up once by the old portal's `grant-roles` command), so a
--    fresh server would get none. This file writes down exactly what the live warehouse has today (checked read-only on
--    2 Dec 2026) and adds the REVOKEs from PUBLIC:
--      - ellementry_metrics (login): CONNECT; USAGE on mart; SELECT on every mart relation, and on new ones through
--        dw_owner's default privileges. Nothing on raw, stg, core, meta, ref, insight or app. (USAGE on public stays: every
--        role has it through PUBLIC, and PUBLIC cannot create there.)
--      - ellementry_app (nologin): CONNECT; USAGE on app; SELECT, INSERT, UPDATE, DELETE on the app tables; USAGE, SELECT
--        on the app sequences. Only when the schema app exists (a fresh build has none; it came from the old portal).
--      - PUBLIC: no CONNECT on this database, nothing on the warehouse schemas. TEMP for PUBLIC is unchanged.
--  * Every relation, function, sequence and type in the warehouse schemas, and the schemas themselves, are given to
--    dw_owner. The daily job connects as postgres, so 52 relations (stg 24, raw 13, mart 11, core 4) and one function
--    were owned by postgres. Grants on an object are kept when its owner changes. The transform then builds as dw_owner
--    (transform/__main__.py: SET ROLE dw_owner when ownership is clean), so the stg tables it re-creates stay dw_owner's.
--  * Roles are created only when missing, WITHOUT a password: set one by hand (\password) or use peer authentication.
--    Existing roles are not altered. Run as a superuser (dw.py uses the admin login): changing an owner needs it.
--  * Safe to run again: after a new migration applied as postgres, run this file again to give the new objects to dw_owner.
-- =============================================================================

-- 1. Roles (created when missing; never a password here)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dw_owner') THEN
        CREATE ROLE dw_owner LOGIN;                 -- owns the database and every warehouse object
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ellementry_metrics') THEN
        CREATE ROLE ellementry_metrics LOGIN;       -- the app's read-only connection to mart
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ellementry_app') THEN
        CREATE ROLE ellementry_app NOLOGIN;         -- the old portal's app schema; not used to log in today
    END IF;
END $$;

-- 2. Ownership: every warehouse object to dw_owner (where it is not already)
DO $$
DECLARE
    r record;
    warehouse_schemas text[] := ARRAY['meta', 'ref', 'raw', 'stg', 'core', 'mart', 'insight', 'app'];
BEGIN
    -- the schemas themselves (a fresh build run as postgres creates them as postgres)
    FOR r IN SELECT n.nspname FROM pg_namespace n
             WHERE n.nspname = ANY (warehouse_schemas) AND n.nspowner <> 'dw_owner'::regrole LOOP
        EXECUTE format('ALTER SCHEMA %I OWNER TO dw_owner', r.nspname);
    END LOOP;

    -- tables, views, materialized views, foreign tables, standalone sequences, composite types. Indexes, TOAST tables and
    -- a table's own row type follow their table; a sequence owned by a column (serial / identity) follows its table too,
    -- so only sequences that belong to no column are changed directly. Objects of extensions are left alone.
    FOR r IN SELECT c.oid, c.relkind, format('%I.%I', n.nspname, c.relname) AS name
             FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = ANY (warehouse_schemas)
               AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S', 'c')
               AND c.relowner <> 'dw_owner'::regrole
               AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid
                                 AND d.deptype = 'e')
               AND NOT (c.relkind = 'S' AND EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass
                          AND d.objid = c.oid AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')))
             ORDER BY c.relkind, 3 LOOP
        EXECUTE format('ALTER %s %s OWNER TO dw_owner',
                       CASE r.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'f' THEN 'FOREIGN TABLE'
                                      WHEN 'S' THEN 'SEQUENCE' WHEN 'c' THEN 'TYPE' ELSE 'TABLE' END, r.name);
    END LOOP;

    -- functions, procedures and aggregates
    FOR r IN SELECT p.oid, p.prokind FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
             WHERE n.nspname = ANY (warehouse_schemas) AND p.proowner <> 'dw_owner'::regrole
               AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid
                                 AND d.deptype = 'e') LOOP
        EXECUTE format('ALTER %s %s OWNER TO dw_owner', CASE r.prokind WHEN 'a' THEN 'AGGREGATE' ELSE 'ROUTINE' END,
                       r.oid::regprocedure);
    END LOOP;

    -- standalone types: domains, enums, ranges (composite types are done above; row types, array types and
    -- multiranges follow their table or base type)
    FOR r IN SELECT t.oid FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
             WHERE n.nspname = ANY (warehouse_schemas) AND t.typowner <> 'dw_owner'::regrole
               AND t.typtype IN ('d', 'e', 'r')
               AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_type'::regclass AND d.objid = t.oid
                                 AND d.deptype = 'e') LOOP
        EXECUTE format('ALTER TYPE %s OWNER TO dw_owner', r.oid::regtype);
    END LOOP;
END $$;

-- 3. Nothing for PUBLIC: no CONNECT on this database, nothing on the warehouse schemas
DO $$
BEGIN
    EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO ellementry_metrics', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO ellementry_app', current_database());   -- had it through PUBLIC
END $$;
REVOKE ALL ON SCHEMA raw FROM PUBLIC;
REVOKE ALL ON SCHEMA stg FROM PUBLIC;
REVOKE ALL ON SCHEMA core FROM PUBLIC;
REVOKE ALL ON SCHEMA meta FROM PUBLIC;
REVOKE ALL ON SCHEMA ref FROM PUBLIC;
REVOKE ALL ON SCHEMA insight FROM PUBLIC;
REVOKE ALL ON SCHEMA mart FROM PUBLIC;                -- mart is read through ellementry_metrics only
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'app') THEN
        REVOKE ALL ON SCHEMA app FROM PUBLIC;
    END IF;
END $$;

-- 4. ellementry_metrics: read mart, nothing else
GRANT USAGE ON SCHEMA mart TO ellementry_metrics;
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO ellementry_metrics;
ALTER DEFAULT PRIVILEGES FOR ROLE dw_owner IN SCHEMA mart GRANT SELECT ON TABLES TO ellementry_metrics;

-- 5. ellementry_app: the app schema, as today
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'app') THEN
        GRANT USAGE ON SCHEMA app TO ellementry_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO ellementry_app;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO ellementry_app;
    END IF;
END $$;

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.31', '995_roles.sql', 'Roles, grants and REVOKEs from PUBLIC in code; every warehouse object owned by dw_owner (S7)')
ON CONFLICT (migration_file) DO NOTHING;
