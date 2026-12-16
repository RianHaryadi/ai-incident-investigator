#!/bin/sh
# Keep the operator key server-side; the API verifies dashboard sessions.
set -eu

AUTH_DIR=/tmp/nginx-auth
OPERATOR_API_KEY="${OPERATOR_API_KEY:-}"

case "$OPERATOR_API_KEY" in
    ''|*[!A-Za-z0-9._~-]*)
        echo "operator credential must contain only URL-safe characters" >&2
        exit 1
        ;;
esac
if [ "${#OPERATOR_API_KEY}" -lt 32 ]; then
    echo "operator credential must be at least 32 characters long" >&2
    exit 1
fi

umask 077
mkdir -p "$AUTH_DIR"
chmod 0700 "$AUTH_DIR"
printf 'proxy_set_header X-Operator-Key %s;\n' "$OPERATOR_API_KEY" > "$AUTH_DIR/20-operator-key.snippet"
printf 'auth_request /_dashboard_auth;\n' > "$AUTH_DIR/10-session-auth.conf"

nginx -t
exec "$@"
