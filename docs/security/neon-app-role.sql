-- Least-privilege role for the app (ASVS v5.0.0-13.2.3 no default credential, 13.3.2 least privilege).
-- Today the app connects as neondb_owner: CREATEROLE, CREATEDB, BYPASSRLS, member of neon_superuser
-- (pg_read_all_data, pg_write_all_data). Run as neondb_owner, AFTER the tables exist (they do).
--
-- Create the role itself in the Neon console or with `neon roles create --name tessiture_app` so Neon
-- generates and stores the password; then run this, then put the role's POOLED connection string in Render's
-- DATABASE_URL. Startup only runs create_all(checkfirst), which issues no DDL when the tables exist.

REVOKE ALL ON SCHEMA public FROM tessiture_app;
GRANT USAGE ON SCHEMA public TO tessiture_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON users, lists, slots, events, survey TO tessiture_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tessiture_app;

-- Check: expect only the four DML privileges, on the five tables
SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type)
FROM information_schema.role_table_grants WHERE grantee = 'tessiture_app' GROUP BY 1 ORDER BY 1;

-- Note: `musicrec app-report` reads pg_database_size and the export; run it with the owner URL from your machine,
-- never from Render.
