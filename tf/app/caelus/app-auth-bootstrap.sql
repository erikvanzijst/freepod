-- The app authentication service's database role, applied on every rollout.
--
-- app-auth sits on an internet-facing authentication path: its broker decides
-- which hosts may receive a sign-in code, and its verifier redeems those codes.
-- It connects as this role rather than the platform's own, so a bug in it can
-- read only what the eligibility query names and write only its own tables.
--
-- Idempotent by construction, because it runs again on every rollout. It runs
-- *after* `alembic upgrade head`, since a grant needs the table to exist.
--
-- Required psql variables:
--   app_auth_password    password for the caelus_app_auth role

\set ON_ERROR_STOP on

SET client_min_messages = warning;

-- One transaction, so the converge below is atomic. Privileges are
-- transactional in PostgreSQL: until COMMIT, the running service keeps seeing
-- its old grants, rather than a gap between the REVOKEs and the GRANTs in which
-- every sign-in would fail with permission denied.
BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'caelus_app_auth') THEN
        CREATE ROLE caelus_app_auth LOGIN;
    END IF;
END
$$;

ALTER ROLE caelus_app_auth WITH
    LOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS
    PASSWORD :'app_auth_password';

-- Converge rather than accumulate, as for caelus_ssh_resolver. Column grants
-- are revoked by the table-level REVOKE ALL, so re-granting below is exact.
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM caelus_app_auth;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM caelus_app_auth;
REVOKE ALL PRIVILEGES ON SCHEMA public FROM caelus_app_auth;

GRANT USAGE ON SCHEMA public TO caelus_app_auth;

-- Eligibility: is this host a live deployment whose *applied* release enabled
-- authentication, in its user values or its template's system values? Column
-- grants, not table grants: `deployment_release` also carries build and error
-- detail the broker has no use for. Vars and database passwords live in tables this role is never
-- granted.
GRANT SELECT (id, hostname, status, applied_release_id, user_id) ON TABLE deployment TO caelus_app_auth;
-- Branding: the deployment's own name and icon, falling back to its product's.
GRANT SELECT (display_name, description, rel_icon_path) ON TABLE deployment TO caelus_app_auth;
GRANT SELECT (id, template_id, values_json) ON TABLE deployment_release TO caelus_app_auth;
GRANT SELECT (id, product_id, system_values_json) ON TABLE product_template_version TO caelus_app_auth;
GRANT SELECT (id, name, slug, rel_icon_path) ON TABLE product TO caelus_app_auth;

-- Access: a `listed` deployment admits its owner, recognized by the Keycloak
-- subject their record is bound to (by email while it is unbound), and its
-- access list. The list is the owner's, written through the API; this role
-- only ties an entry to the subject that first signs in with it.
GRANT SELECT (id, email, keycloak_subject) ON TABLE "user" TO caelus_app_auth;
-- Sign-ins disclose an account's handle: `preferred_username`, `X-Freepod-Username`.
GRANT SELECT (handle, deleted_at) ON TABLE "user" TO caelus_app_auth;
GRANT SELECT ON TABLE app_access_entry TO caelus_app_auth;
GRANT UPDATE (subject, name, bound_at) ON TABLE app_access_entry TO caelus_app_auth;

-- Its own records. No UPDATE: consent is inserted once, codes are inserted and
-- then deleted on redemption or expiry.
GRANT SELECT, INSERT, DELETE ON TABLE app_auth_consent TO caelus_app_auth;
GRANT SELECT, INSERT, DELETE ON TABLE app_auth_code TO caelus_app_auth;
GRANT SELECT, INSERT, DELETE ON TABLE app_auth_oidc_code TO caelus_app_auth;

-- Signing browsers out of apps. A sign-in is upserted on every OIDC sign-in,
-- hence UPDATE; an ended session is inserted once. app-auth purges both.
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app_auth_sign_in TO caelus_app_auth;
GRANT SELECT, INSERT, DELETE ON TABLE app_auth_ended_session TO caelus_app_auth;

-- Telling an owner that someone they invited has signed in. Queue-only, and to
-- Freepod users only: without recipient_email it cannot mail arbitrary
-- addresses through the relay.
GRANT INSERT (kind, recipient_user_id, subject, heading, body, action_label, action_url, reason, dedupe_key)
    ON TABLE notification_outbox TO caelus_app_auth;

COMMIT;
