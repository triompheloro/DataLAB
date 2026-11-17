#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Starts the identity server with the secrets of its folder in the secrets volume, which are
# given to the server's process only, never through datalab.env or the Compose file. Imports the
# `datalab` realm at first start (an existing realm is left as it is). `realm` as argument prints
# the realm file that would be imported, and exits.
#
# Variables (deployment.md, "Configuration"): DL_HOSTNAME, DL_OIDC_CLIENT_ID, DL_OIDC_GROUPS_CLAIM,
# DL_SMTP_URL: smtp://[user@]host[:port]?from=address (STARTTLS) or smtps://… (TLS), user and
# address percent-encoded; the account's password is the secret smtp_password. Without a mail
# server, password reset is done by an administrator (FR-WS-008).
set -euo pipefail
secrets=/run/secrets/datalab
: "${DL_HOSTNAME:?DL_HOSTNAME is required}"

secret() { local value; value="$(<"$secrets/$1")"; printf '%s' "$value"; }
decode() { local text="${1//+/ }"; printf '%b' "${text//%/\\x}"; }

export KC_HOSTNAME="https://${DL_HOSTNAME}/auth"
export KC_DB_PASSWORD="$(secret database_password)"
export KC_BOOTSTRAP_ADMIN_USERNAME=admin
export KC_BOOTSTRAP_ADMIN_PASSWORD="$(secret admin_password)"
export DL_OIDC_CLIENT_SECRET="$(secret oidc_client_secret)"

# The realm file is written at each start into the import folder (a tmpfs): the template, with
# the mail server when there is one. Keycloak itself replaces the other ${…} placeholders.
json() { local text="${1//\\/\\\\}"; printf '%s' "${text//\"/\\\"}"; }
realm="$(</opt/keycloak/datalab/datalab-realm.json)"
reset=false
smtp="${DL_SMTP_URL:-}"
if [[ -n "$smtp" ]]; then
  pattern='^(smtps?)://(([^:@/]+)@)?([A-Za-z0-9.-]+)(:([0-9]{1,5}))?/?\?from=([^&]+)$'
  if [[ ! "$smtp" =~ $pattern ]]; then
    echo "DL_SMTP_URL: expected smtp://[user@]host[:port]?from=address" >&2
    exit 2
  fi
  scheme="${BASH_REMATCH[1]}" user="$(decode "${BASH_REMATCH[3]}")" host="${BASH_REMATCH[4]}"
  from="$(decode "${BASH_REMATCH[7]}")" port="${BASH_REMATCH[6]}" ssl=false starttls=false
  if [[ "$scheme" == smtps ]]; then ssl=true port="${port:-465}"; else starttls=true port="${port:-587}"; fi
  server="\"host\": \"$(json "$host")\", \"port\": \"$port\", \"from\": \"$(json "$from")\""
  server+=", \"ssl\": \"$ssl\", \"starttls\": \"$starttls\""
  if [[ -n "$user" ]]; then
    server+=", \"auth\": \"true\", \"user\": \"$(json "$user")\""
    server+=", \"password\": \"$(json "$(secret smtp_password)")\""
  fi
  block="\"smtpServer\": {$server}"
  realm="${realm/\"smtpServer\": \{\}/$block}"
  reset=true
fi
# Reset by email link only with a mail server; otherwise an administrator sets a temporary
# password (FR-WS-008).
realm="${realm/\"resetPasswordAllowed\": \"\$\{DL_RESET_BY_EMAIL\}\"/\"resetPasswordAllowed\": $reset}"
# `datalab-keycloak realm` prints the realm file instead of starting, for checks.
if [[ "${1:-}" == realm ]]; then
  printf '%s\n' "$realm"
  exit 0
fi
mkdir -p /opt/keycloak/data/import
printf '%s\n' "$realm" > /opt/keycloak/data/import/datalab-realm.json

exec /opt/keycloak/bin/kc.sh start --optimized --import-realm
