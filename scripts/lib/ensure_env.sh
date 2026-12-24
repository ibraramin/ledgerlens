# shellcheck shell=bash
# Ensure deploy/.env exists with locally generated auth secrets.
# deploy/.env is gitignored; secrets are generated on the machine and never committed.
ROOT="${ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
ENV_FILE="$ROOT/deploy/.env"
[ -f "$ENV_FILE" ] || cp "$ROOT/deploy/.env.example" "$ENV_FILE"

_env_get() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -1; }
_env_set() {
  python3 - "$ENV_FILE" "$1" "$2" <<'PY'
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
key = sys.argv[2]
value = sys.argv[3]
lines = path.read_text().splitlines()
out: list[str] = []
found = False
for line in lines:
    if line.startswith(key + "="):
        out.append(f"{key}={value}")
        found = True
    else:
        out.append(line)
if not found:
    out.append(f"{key}={value}")
path.write_text("\n".join(out) + "\n")
PY
}
_gen_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    python3 -c 'import secrets; print(secrets.token_hex(32))'
  fi
}

_jwt="$(_env_get LL_JWT_SECRET)"
case "$_jwt" in
  ""|local-dev-only-change-me-*)
    _jwt="$(_gen_secret)"
    _env_set LL_JWT_SECRET "$_jwt"
    ;;
esac
_admin_pw="$(_env_get LL_ADMIN_PASSWORD)"
case "$_admin_pw" in
  ""|ledgerlens-admin)
    _admin_pw="$(_gen_secret | cut -c1-32)"
    _env_set LL_ADMIN_PASSWORD "$_admin_pw"
    ;;
esac
_admin_email="$(_env_get LL_ADMIN_EMAIL)"
if [ -z "$_admin_email" ]; then
  _admin_email="admin@ledgerlens.local"
  _env_set LL_ADMIN_EMAIL "$_admin_email"
fi
_settings_key="$(_env_get LL_SETTINGS_ENC_KEY)"
if [ -z "$_settings_key" ]; then
  _settings_key="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
  _env_set LL_SETTINGS_ENC_KEY "$_settings_key"
  chmod 600 "$ENV_FILE" || true
fi
export LL_JWT_SECRET="$_jwt" LL_ADMIN_EMAIL="$_admin_email" LL_ADMIN_PASSWORD="$_admin_pw"
