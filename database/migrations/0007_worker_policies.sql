-- The worker processes jobs for every tenant. Instead of the BYPASSRLS role attribute
-- (which managed services such as Amazon RDS do not let the master user grant), the worker
-- role receives explicit permissive policies. Its table grants (0002/0004) stay narrow.
DO $$
DECLARE t text;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_worker') THEN
    FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relrowsecurity
    LOOP
      EXECUTE format('CREATE POLICY %I ON %I TO qstudio_worker USING (true) WITH CHECK (true)', 'worker_' || t, t);
    END LOOP;
  END IF;
END $$;
