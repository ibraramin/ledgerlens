#!/usr/bin/env bash
# Plan 6 security smoke on a fresh auth-enabled compose stack:
#   public probes -> 401 matrix -> login/refresh rotation -> API token lifecycle ->
#   authenticated upload + search -> /metrics gating -> login rate limit (429) -> revoke/logout.
# Leaves no containers/volumes behind.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

API="${API_BASE:-http://127.0.0.1:8000}"
TMP_DIR="${GATE_TMP_DIR:-/var/tmp/opencode}/p6-auth-smoke"
FIXTURE="$ROOT/apps/api/tests/fixtures/sample_invoice.pdf"
mkdir -p "$TMP_DIR"

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"

OVERRIDE="$TMP_DIR/compose.override.yml"
cat > "$OVERRIDE" <<'YAML'
services:
  api:
    environment:
      LL_AUTH_DISABLED: "false"
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
      LL_STATS_CACHE_TTL_S: "0"
  worker:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
  worker-llm:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
YAML
COMPOSE=(docker compose -f "$ROOT/deploy/docker-compose.yml" -f "$OVERRIDE")
cleanup() { "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT

# Admin credentials used by compose defaults (override via env if deploy/.env changed them).
ADMIN_EMAIL="${LL_ADMIN_EMAIL:-admin@ledgerlens.local}"
ADMIN_PASSWORD="${LL_ADMIN_PASSWORD:-ledgerlens-admin}"
json_creds() { jq -n --arg e "$1" --arg p "$2" '{email:$e,password:$p}'; }
fail() { echo "AUTH-SMOKE FAIL: $*" >&2; exit 1; }

echo "== starting clean auth-enabled stack"
"${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
"${COMPOSE[@]}" up -d --build --wait

echo "== public probes (no auth required)"
curl -fsS "$API/health" | jq -e '.status == "ok"' >/dev/null
curl -fsS "$API/ready" | jq -e '.status == "ready"' >/dev/null
INFO="$(curl -fsS "$API/api/v1/system/info")"
echo "$INFO" | jq -e '.auth.enabled == true' >/dev/null
echo "$INFO" | jq -e '(.auth.note | length) > 0' >/dev/null
for secret in "$ADMIN_PASSWORD" "ll_" "jwt" "secret"; do
  case "$secret" in
    ll_|jwt) ;;
    *) echo "$INFO" | grep -qi "$secret" && fail "system info leaks '${secret}'" ;;
  esac
done

echo "== unauthenticated matrix returns 401 envelope"
check_401() { # method path [curl args...]
  local method="$1" path="$2"; shift 2
  local code body
  body="$TMP_DIR/unauth.json"
  code="$(curl -sS -o "$body" -w '%{http_code}' -X "$method" "$@" "$API$path")"
  [ "$code" = "401" ] || fail "expected 401 for $method $path, got $code: $(cat "$body")"
  jq -e '.error.code == "UNAUTHENTICATED" and (.error.request_id | length) > 0' "$body" >/dev/null \
    || fail "bad envelope for $method $path: $(cat "$body")"
}
check_401 GET /api/v1/documents
check_401 GET /api/v1/search?q=invoice
check_401 GET /api/v1/jobs
check_401 GET /api/v1/stats/overview
check_401 GET /api/v1/auth/me
check_401 GET /metrics
check_401 GET /docs
check_401 GET /openapi.json
check_401 POST /api/v1/documents
check_401 GET /api/v1/events/stream

echo "== login: wrong password rejected, correct password returns JWT pair"
BAD_CODE="$(curl -sS -o "$TMP_DIR/bad-login.json" -w '%{http_code}' -X POST "$API/api/v1/auth/login" \
  -H 'Content-Type: application/json' -d "$(json_creds "$ADMIN_EMAIL" "wrong-password")")"
[ "$BAD_CODE" = "401" ] || fail "wrong password returned $BAD_CODE"
jq -e '.error.code == "INVALID_CREDENTIALS"' "$TMP_DIR/bad-login.json" >/dev/null || fail "bad error code"
jq -e '.error.message | test("Invalid email or password")' "$TMP_DIR/bad-login.json" >/dev/null

LOGIN="$(curl -fsS -X POST "$API/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d "$(json_creds "$ADMIN_EMAIL" "$ADMIN_PASSWORD")")"
ACCESS="$(echo "$LOGIN" | jq -r '.access_token // empty')"
REFRESH="$(echo "$LOGIN" | jq -r '.refresh_token // empty')"
[ -n "$ACCESS" ] && [ -n "$REFRESH" ] || fail "login response missing tokens"
[ "$(echo "$ACCESS" | awk -F. '{print NF}')" = "3" ] || fail "access token is not a JWT"
echo "$LOGIN" | jq -e '.token_type == "bearer" and .expires_in > 0 and .user.email != null' >/dev/null

ME="$(curl -fsS "$API/api/v1/auth/me" -H "Authorization: Bearer $ACCESS")"
echo "$ME" | jq -e --arg e "$ADMIN_EMAIL" '.email == $e and .role == "admin"' >/dev/null

echo "== refresh rotation invalidates the old refresh token"
ROT="$(curl -fsS -X POST "$API/api/v1/auth/refresh" -H 'Content-Type: application/json' \
  -d "$(jq -n --arg r "$REFRESH" '{refresh_token:$r}')")"
ACCESS2="$(echo "$ROT" | jq -r '.access_token // empty')"
REFRESH2="$(echo "$ROT" | jq -r '.refresh_token // empty')"
[ -n "$ACCESS2" ] && [ "$ACCESS2" != "$ACCESS" ] && [ "$REFRESH2" != "$REFRESH" ] || fail "refresh did not rotate"
REPLAY_CODE="$(curl -sS -o "$TMP_DIR/replay.json" -w '%{http_code}' -X POST "$API/api/v1/auth/refresh" \
  -H 'Content-Type: application/json' -d "$(jq -n --arg r "$REFRESH" '{refresh_token:$r}')")"
[ "$REPLAY_CODE" = "401" ] || fail "old refresh token replay returned $REPLAY_CODE"

echo "== API token create (plaintext once), list metadata, authenticate"
CREATED="$(curl -fsS -X POST "$API/api/v1/tokens" -H "Authorization: Bearer $ACCESS2" \
  -H 'Content-Type: application/json' -d '{"name":"auth smoke","scopes":["read","write"]}')"
TOKEN="$(echo "$CREATED" | jq -r '.token // empty')"
TOKEN_ID="$(echo "$CREATED" | jq -r '.id // empty')"
PREFIX="$(echo "$CREATED" | jq -r '.prefix // empty')"
case "$TOKEN" in ll_*) ;; *) fail "API token has unexpected format: $TOKEN" ;; esac
[ -n "$TOKEN_ID" ] || fail "created token missing id"
LIST="$(curl -fsS "$API/api/v1/tokens" -H "Authorization: Bearer $ACCESS2")"
echo "$LIST" | jq -e --arg id "$TOKEN_ID" --arg p "$PREFIX" \
  '.tokens | length == 1 and .[0].id == $id and .[0].prefix == $p and (.[0] | has("token") | not)' >/dev/null \
  || fail "token list leaked plaintext or missed metadata: $LIST"
grep -q "$TOKEN" "$TMP_DIR/unauth.json" 2>/dev/null && fail "plaintext token leaked into unauth log"

echo "== authenticated upload + search with the API token"
RESP="$(curl -fsS -X POST "$API/api/v1/documents" -H "Authorization: Bearer $TOKEN" \
  -F "files=@$FIXTURE;type=application/pdf" -F "batch_name=auth smoke")"
DOC_ID="$(echo "$RESP" | jq -r '.documents[0].id // .duplicates[0].id // empty')"
[ -n "$DOC_ID" ] || fail "upload did not return a document id: $RESP"
STATUS="queued"
for _ in $(seq 1 80); do
  STATUS="$(curl -fsS "$API/api/v1/documents/$DOC_ID/status" -H "Authorization: Bearer $TOKEN" | jq -r '.status')"
  if [ "$STATUS" = "completed" ]; then break; fi
  [ "$STATUS" = "failed" ] && fail "uploaded fixture failed: $(curl -fsS "$API/api/v1/documents/$DOC_ID" -H "Authorization: Bearer $TOKEN")"
  sleep 0.5
done
[ "$STATUS" = "completed" ] || fail "document did not complete (status=$STATUS)"
SEARCH="$(curl -fsS "$API/api/v1/search?q=INV-2026-0042&mode=keyword" -H "Authorization: Bearer $TOKEN")"
echo "$SEARCH" | jq -e --arg id "$DOC_ID" '(.items | length) >= 1 and any(.items[]; .document.id == $id)' >/dev/null \
  || fail "search did not find the uploaded document: $SEARCH"

echo "== /metrics gated and exposes no tokens"
MCODE="$(curl -sS -o "$TMP_DIR/metrics-unauth.txt" -w '%{http_code}' "$API/metrics")"
[ "$MCODE" = "401" ] || fail "unauthenticated /metrics returned $MCODE"
curl -fsS "$API/metrics" -H "Authorization: Bearer $TOKEN" > "$TMP_DIR/metrics.txt"
grep -q 'ledgerlens_http_requests_total' "$TMP_DIR/metrics.txt" || fail "metrics missing request counter"
grep -q 'ledgerlens_jobs' "$TMP_DIR/metrics.txt" || fail "metrics missing jobs gauge"
grep -q "$TOKEN" "$TMP_DIR/metrics.txt" && fail "plaintext token leaked into /metrics"
grep -q "$ADMIN_PASSWORD" "$TMP_DIR/metrics.txt" && fail "admin password leaked into /metrics"

echo "== login rate limit enforces 429 + Retry-After"
BLOCKED=0
for _ in $(seq 1 15); do
  CODE="$(curl -sS -o "$TMP_DIR/rl.json" -D "$TMP_DIR/rl.headers" -w '%{http_code}' -X POST "$API/api/v1/auth/login" \
    -H 'Content-Type: application/json' -d "$(json_creds "$ADMIN_EMAIL" "wrong-password")")"
  if [ "$CODE" = "429" ]; then
    BLOCKED=1
    break
  fi
  [ "$CODE" = "401" ] || fail "unexpected login rate-limit status $CODE"
done
[ "$BLOCKED" = "1" ] || fail "login bucket never returned 429"
jq -e '.error.code == "RATE_LIMITED"' "$TMP_DIR/rl.json" >/dev/null || fail "429 missing RATE_LIMITED envelope"
RETRY_AFTER="$(awk 'tolower($1)=="retry-after:" {gsub("\r","",$2); print $2}' "$TMP_DIR/rl.headers" | tail -1)"
[ -n "$RETRY_AFTER" ] && [ "$RETRY_AFTER" -ge 1 ] || fail "429 missing Retry-After header"

echo "== revoke API token; logout revokes access + refresh tokens"
REVOKE_CODE="$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE "$API/api/v1/tokens/$TOKEN_ID" -H "Authorization: Bearer $ACCESS2")"
[ "$REVOKE_CODE" = "204" ] || fail "token revoke returned $REVOKE_CODE"
REVOKED_CODE="$(curl -sS -o "$TMP_DIR/revoked.json" -w '%{http_code}' "$API/api/v1/documents" -H "Authorization: Bearer $TOKEN")"
[ "$REVOKED_CODE" = "401" ] || fail "revoked token still works ($REVOKED_CODE)"

LOGOUT_CODE="$(curl -sS -o /dev/null -w '%{http_code}' -X POST "$API/api/v1/auth/logout" \
  -H "Authorization: Bearer $ACCESS2" -H 'Content-Type: application/json' \
  -d "$(jq -n --arg r "$REFRESH2" '{refresh_token:$r}')")"
[ "$LOGOUT_CODE" = "204" ] || fail "logout returned $LOGOUT_CODE"
ME_AFTER="$(curl -sS -o /dev/null -w '%{http_code}' "$API/api/v1/auth/me" -H "Authorization: Bearer $ACCESS2")"
[ "$ME_AFTER" = "401" ] || fail "access token still valid after logout ($ME_AFTER)"
REFRESH_AFTER="$(curl -sS -o /dev/null -w '%{http_code}' -X POST "$API/api/v1/auth/refresh" \
  -H 'Content-Type: application/json' -d "$(jq -n --arg r "$REFRESH2" '{refresh_token:$r}')")"
[ "$REFRESH_AFTER" = "401" ] || fail "refresh token still valid after logout ($REFRESH_AFTER)"

cleanup
trap - EXIT
echo "AUTH-SMOKE OK (login/refresh/tokens/upload/search/metrics/rate-limit/logout)"
