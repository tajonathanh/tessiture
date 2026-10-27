-- Least-privilege role for the app (ASVS v5.0.0-13.2.3 no default credential, 13.3.2 least privilege).
-- Applied to the production branch on 2026-10-27; kept here to redo it on a new branch or project.
--
-- The role MUST be created with SQL: Neon makes every role created in the console, CLI or API a member of
-- neon_superuser (CREATEROLE, CREATEDB, BYPASSRLS, pg_read_all_data, pg_write_all_data), and that membership
-- cannot be revoked. Run as neondb_owner, after the tables exist. Startup only runs create_all(checkfirst),
-- which issues no DDL when the tables exist.

-- A random password nobody sees; set the real one with Neon's "Reset password" to get a connection string.
DO $$ BEGIN
  EXECUTE format('CREATE ROLE tessiture_rw LOGIN PASSWORD %L',
                 replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', ''));
END $$;

GRANT USAGE ON SCHEMA public TO tessiture_rw;
GRANT SELECT, INSERT, UPDATE, DELETE ON users, lists, slots, events, survey TO tessiture_rw;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tessiture_rw;

-- Check, connected as tessiture_rw: every flag false, and CREATE TABLE fails with "permission denied"
SELECT has_schema_privilege('public', 'CREATE') AS can_create_tables,
       (SELECT rolcreaterole OR rolcreatedb OR rolbypassrls OR rolsuper FROM pg_roles WHERE rolname = current_user) AS admin,
       pg_has_role('neon_superuser', 'MEMBER') AS in_neon_superuser,
       pg_has_role('pg_read_all_data', 'MEMBER') AS reads_all_data;

-- Note: `musicrec app-report` reads pg_database_size and the export; run it with the owner URL from your machine,
-- never from Render.
