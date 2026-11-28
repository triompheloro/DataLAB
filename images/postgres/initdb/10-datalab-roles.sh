#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# The database roles of data-model.md, "Conventions for the schema", created on first start.
# Passwords are read from the secrets volume by psql itself: they never appear in a command line.
set -eu
psql --set ON_ERROR_STOP=1 --username postgres --dbname postgres <<'SQL'
\set owner_password `cat /run/secrets/datalab/owner_password`
\set services_password `cat /run/secrets/datalab/services_password`
\set keycloak_password `cat /run/secrets/datalab/keycloak_password`
\set sync_password `cat /run/secrets/datalab/sync_password`
CREATE ROLE datalab_owner LOGIN PASSWORD :'owner_password';
CREATE ROLE datalab_app NOLOGIN;
CREATE ROLE datalab LOGIN PASSWORD :'services_password' IN ROLE datalab_app;
-- The sync service's role (#158, decision 6) and the login role that is its member.
CREATE ROLE datalab_sync NOLOGIN;
CREATE ROLE datalab_sync_login LOGIN PASSWORD :'sync_password' IN ROLE datalab_sync;
CREATE DATABASE datalab OWNER datalab_owner;
-- No temporary objects and no connection for anyone not named (WP-M1-05 sheet).
REVOKE ALL ON DATABASE datalab FROM PUBLIC;
GRANT CONNECT ON DATABASE datalab TO datalab_app, datalab_sync;
-- The identity server's own database and role (deployment.md, "Topology"), apart from DataLab's.
CREATE ROLE keycloak LOGIN PASSWORD :'keycloak_password';
CREATE DATABASE keycloak OWNER keycloak;
REVOKE ALL ON DATABASE keycloak FROM PUBLIC;
GRANT CONNECT, CREATE, TEMPORARY ON DATABASE keycloak TO keycloak;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;
SQL
