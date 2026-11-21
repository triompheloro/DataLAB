#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Writes the parts of the gateway configuration that depend on datalab.env, then starts Caddy
# (`validate` checks the configuration instead). Variables (deployment.md, "Configuration"):
# DL_HOSTNAME, DL_TLS_MODE, DL_ACME_CA, DL_ALLOWED_CLIENT_RANGES, DL_TRUSTED_PROXIES,
# DL_AUTH_BUNDLED_IDP, DL_CSP_REPORT_ONLY. Lists may
# be separated by commas or spaces.
set -eu
: "${DL_HOSTNAME:?DL_HOSTNAME is required}"
DL_TLS_MODE="${DL_TLS_MODE:-self-signed}"
DL_ALLOWED_CLIENT_RANGES="${DL_ALLOWED_CLIENT_RANGES:-10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 fc00::/7 127.0.0.0/8 ::1/128}"
DL_TRUSTED_PROXIES="${DL_TRUSTED_PROXIES:-}"
generated=/config/generated
mkdir -p "$generated"

# The content security policy is enforced, or only reported while developing (#70, decision 5).
case "${DL_CSP_REPORT_ONLY:-off}" in
  off)
    export DATALAB_CSP_HEADER=Content-Security-Policy
    export DATALAB_CSP_OTHER=Content-Security-Policy-Report-Only ;;
  on)
    echo "warning: DL_CSP_REPORT_ONLY is on: the content security policy is reported, not enforced. For development only." >&2
    export DATALAB_CSP_HEADER=Content-Security-Policy-Report-Only
    export DATALAB_CSP_OTHER=Content-Security-Policy ;;
  *)
    echo "DL_CSP_REPORT_ONLY: must be on or off" >&2
    exit 2 ;;
esac

list() { printf '%s' "$1" | tr ',' ' ' | tr -s ' '; }
export DATALAB_ALLOWED_RANGES="$(list "$DL_ALLOWED_CLIENT_RANGES")"

case "$DL_TLS_MODE" in
  self-signed|provided)
    printf 'tls /run/secrets/datalab/public/cert.pem /run/secrets/datalab/public/key.pem\n' \
      > "$generated/tls.caddy" ;;
  auto)
    : "${DL_ACME_CA:?DL_ACME_CA is required when DL_TLS_MODE=auto}"
    case "$DL_ACME_CA" in
      https://*) ;;
      *) echo "DL_ACME_CA: must be an https:// address" >&2; exit 2 ;;
    esac
    if printf '%s' "$DL_ACME_CA" | grep -q '[[:space:]{}]'; then
      echo "DL_ACME_CA: must be one address" >&2; exit 2
    fi
    {
      printf 'tls {\n\tca %s\n' "$DL_ACME_CA"
      # The internal ACME server's own authority, when install was given one.
      if [ -f /run/secrets/datalab/public/acme-root.pem ]; then
        printf '\tca_root /run/secrets/datalab/public/acme-root.pem\n'
      fi
      printf '}\n'
    } > "$generated/tls.caddy" ;;
  *)
    echo "DL_TLS_MODE: must be auto, provided or self-signed" >&2
    exit 2 ;;
esac

# One `servers` block: Caddy refuses two for the same listeners. Behind trusted proxies, the
# client is the right-most address of X-Forwarded-For that is not a trusted proxy, so a client
# cannot pass for an allowed address by prepending one.
{
  printf 'servers {\n\tprotocols h1 h2\n'
  if [ -n "$(list "$DL_TRUSTED_PROXIES")" ]; then
    printf '\ttrusted_proxies static %s\n' "$(list "$DL_TRUSTED_PROXIES")"
    printf '\ttrusted_proxies_strict\n\tclient_ip_headers X-Forwarded-For\n'
  fi
  printf '}\n'
} > "$generated/servers.caddy"

# The bundled identity server (DL_AUTH_BUNDLED_IDP, default true): only the `datalab` realm's
# pages, their resources and that realm's administration console are routed (deployment.md,
# `keycloak`); the `master` realm and every other path under /auth are not found.
if [ "${DL_AUTH_BUNDLED_IDP:-true}" = false ]; then
  : > "$generated/identity.caddy"
else
  cat > "$generated/identity.caddy" <<'CADDY'
@identity path /auth/realms/datalab/* /auth/resources/* /auth/admin/datalab/console/* /auth/admin/realms/datalab/* /auth/admin/serverinfo
handle @identity {
	reverse_proxy https://keycloak:8443 {
		transport http {
			tls_trust_pool file /run/secrets/datalab/tls/ca.pem
			tls_server_name keycloak
		}
	}
}
@identity_other path /auth /auth/*
respond @identity_other 404
CADDY
fi

if [ "${1:-}" = validate ]; then
  exec caddy validate --config /etc/datalab/Caddyfile --adapter caddyfile
fi
exec caddy run --config /etc/datalab/Caddyfile --adapter caddyfile
