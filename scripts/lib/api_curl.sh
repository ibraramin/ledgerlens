# Bearer-auth wrapper for smoke/bench scripts (Plan 6).
# Usage: source scripts/lib/api_curl.sh (after ROOT and API are set), then call api_curl ...
# Lazily logs in with the configured admin credentials on first use; falls back to an
# unauthenticated curl so public probes (/health, /ready) still work during startup.
LL_ADMIN_EMAIL="${LL_ADMIN_EMAIL:-admin@ledgerlens.local}"
LL_ADMIN_PASSWORD="${LL_ADMIN_PASSWORD:-ledgerlens-admin}"
LL_TOKEN="${LL_TOKEN:-}"

ll_login() {
  local body
  body="$(curl -sS -X POST "$API/api/v1/auth/login" -H 'Content-Type: application/json' \
    -d "$(jq -n --arg e "$LL_ADMIN_EMAIL" --arg p "$LL_ADMIN_PASSWORD" '{email:$e,password:$p}')" 2>/dev/null || true)"
  LL_TOKEN="$(printf '%s' "$body" | jq -r '.access_token // empty' 2>/dev/null || true)"
  [ -n "$LL_TOKEN" ]
}

api_curl() {
  if [ -z "${LL_TOKEN:-}" ]; then
    ll_login || true
  fi
  if [ -n "${LL_TOKEN:-}" ]; then
    curl -H "Authorization: Bearer $LL_TOKEN" "$@"
  else
    curl "$@"
  fi
}
