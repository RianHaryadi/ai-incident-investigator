#!/bin/sh
# Dashboard entrypoint: generate the nginx configuration snippets from the
# runtime environment, then exec nginx.
#
# Two secrets are handled here, and neither is ever printed:
#
#   DASHBOARD_BASIC_AUTH_USER / PASSWORD -> the htpasswd file that protects
#   the whole dashboard (including /api/).
#   OPERATOR_API_KEY -> the X-Operator-Key header that the API requires on
#   every mutating endpoint. The browser never sees this credential: this
#   trusted container injects it into the proxied /api/ requests, so the key
#   never reaches the browser bundle, the browser's memory, or the logs.
#
# Fail closed: a missing, too short, or unsafe value stops the container at
# startup.
set -eu

AUTH_DIR=/tmp/nginx-auth
AUTH_USER="${DASHBOARD_BASIC_AUTH_USER:-}"
AUTH_PASSWORD="${DASHBOARD_BASIC_AUTH_PASSWORD:-}"
OPERATOR_API_KEY="${OPERATOR_API_KEY:-}"

if [ -z "$AUTH_USER" ] || [ -z "$AUTH_PASSWORD" ]; then
    echo "dashboard basic auth is not configured: set DASHBOARD_BASIC_AUTH_USER and DASHBOARD_BASIC_AUTH_PASSWORD" >&2
    exit 1
fi

case "$AUTH_USER" in
    *[!A-Za-z0-9._~-]*)
        echo "dashboard basic auth username is rejected: it must only contain URL-safe characters (A-Z a-z 0-9 . _ ~ -)" >&2
        exit 1
        ;;
esac

if [ -z "$OPERATOR_API_KEY" ]; then
    echo "operator credential is not configured: set OPERATOR_API_KEY" >&2
    exit 1
fi

# The key is written into an nginx config file, so it must not contain
# characters that would end the directive, start a comment, or break the
# quoted value. Only URL-safe characters are accepted.
case "$OPERATOR_API_KEY" in
    *[!A-Za-z0-9._~-]*)
        echo "operator credential is rejected: it must only contain URL-safe characters (A-Z a-z 0-9 . _ ~ -)" >&2
        exit 1
        ;;
esac

OPERATOR_KEY_LENGTH="$(printf '%s' "$OPERATOR_API_KEY" | wc -c | tr -d ' ')"
if [ "$OPERATOR_KEY_LENGTH" -lt 32 ]; then
    echo "operator credential is rejected: it must be at least 32 characters long" >&2
    exit 1
fi

mkdir -p "$AUTH_DIR"
chmod 0700 "$AUTH_DIR"

# Prefer the image's own hashing tool; fall back to openssl. Neither prints
# the password.
if command -v mkpasswd >/dev/null 2>&1; then
    AUTH_HASH="$(printf '%s\n' "$AUTH_PASSWORD" | mkpasswd -m sha512)"
elif command -v openssl >/dev/null 2>&1; then
    AUTH_HASH="$(printf '%s\n' "$AUTH_PASSWORD" | openssl passwd -6 -stdin)"
else
    echo "no password hashing tool available in the image" >&2
    exit 1
fi

umask 077
printf '%s:%s\n' "$AUTH_USER" "$AUTH_HASH" > "$AUTH_DIR/htpasswd"

# The operator snippet carries the plain key, so it stays 0600 inside the
# 0700 directory. The extension differs from the basic-auth snippet on
# purpose: the server level wildcard includes *.conf, and the operator
# snippet must only be applied to the /api/ location.
printf 'proxy_set_header X-Operator-Key %s;\n' "$OPERATOR_API_KEY" > "$AUTH_DIR/20-operator-key.snippet"
chmod 0600 "$AUTH_DIR/20-operator-key.snippet"

umask 022
cat > "$AUTH_DIR/10-basic-auth.conf" <<'EOF'
auth_basic "Investigator";
auth_basic_user_file /tmp/nginx-auth/htpasswd;
EOF

# Fail closed before the server accepts traffic.
nginx -t

exec "$@"
