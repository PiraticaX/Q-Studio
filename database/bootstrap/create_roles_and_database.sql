-- Run once as a PostgreSQL superuser (local) or the RDS master user (AWS).
-- Replace the passwords. In AWS, store them in Secrets Manager (see AWS_DEPLOYMENT.md).
--   psql "postgresql://postgres@localhost:5432/postgres" -v owner_pw='...' -v app_pw='...' -v worker_pw='...' \
--        -f database/bootstrap/create_roles_and_database.sql
CREATE ROLE qstudio_owner  LOGIN PASSWORD :'owner_pw';
CREATE ROLE qstudio_app    LOGIN PASSWORD :'app_pw'    NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE qstudio_worker LOGIN PASSWORD :'worker_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE DATABASE qstudio OWNER qstudio_owner ENCODING 'UTF8';
\connect qstudio
ALTER SCHEMA public OWNER TO qstudio_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE qstudio FROM PUBLIC;
GRANT CONNECT ON DATABASE qstudio TO qstudio_app, qstudio_worker;
