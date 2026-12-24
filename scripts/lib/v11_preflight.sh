# shellcheck shell=bash
# Preflight validation for v1.1 cloud LLM / OCR evaluation passes.
#
# These helpers only ever print variable NAMES and remediation hints. They must never
# echo API key, header or URL values: error messages below intentionally omit them.

v11_is_local_url() {
  local url="${1:-}"
  case "$url" in
    http://127.0.0.1|http://127.0.0.1[:/]*|\
    http://localhost|http://localhost[:/]*|\
    "http://[::1]"|"http://[::1]"[:/]*|\
    http://host.docker.internal[:/]*)
      return 0
      ;;
    *) return 1 ;;
  esac
}

v11_validate_llm_style() {
  local style="${LL_LLM_API_STYLE:-chat_completions}"
  style="$(printf '%s' "$style" | tr '[:upper:]' '[:lower:]')"
  case "$style" in
    chat_completions|responses) return 0 ;;
    *)
      echo "ERROR: LL_LLM_API_STYLE must be chat_completions or responses (value not shown)" >&2
      return 2
      ;;
  esac
}

v11_validate_extra_headers() {
  local raw="${LL_LLM_EXTRA_HEADERS:-}"
  [ -z "$raw" ] && return 0
  if ! printf '%s' "$raw" | python3 -c 'import json, sys
try:
    value = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
raise SystemExit(0 if isinstance(value, dict) else 1)' 2>/dev/null; then
    echo "ERROR: LL_LLM_EXTRA_HEADERS must be a JSON object (value not shown)" >&2
    return 2
  fi
  return 0
}

v11_check_cloud_llm_env() {
  local missing=""
  [ -n "${LL_LLM_API_KEY:-}" ] || missing="$missing LL_LLM_API_KEY"
  [ -n "${LL_LLM_BASE_URL:-}" ] || missing="$missing LL_LLM_BASE_URL"
  [ -n "${LL_LLM_MODEL:-}" ] || missing="$missing LL_LLM_MODEL"
  missing="${missing# }"
  if [ -n "$missing" ]; then
    echo "ERROR: cloud LLM pass requires $missing (export from a gitignored local env file; never echo the key)" >&2
    return 2
  fi
  case "${LL_LLM_BASE_URL}" in
    http://*|https://*) ;;
    *)
      echo "ERROR: LL_LLM_BASE_URL must start with http:// or https:// (value not shown)" >&2
      return 2
      ;;
  esac
  v11_validate_llm_style || return $?
  v11_validate_extra_headers || return $?
  return 0
}

v11_check_ocr_env() {
  local engine fallback primary_remote fallback_remote remote_needed missing
  engine="$(printf '%s' "${LL_OCR_ENGINE:-rapidocr}" | tr '[:upper:]' '[:lower:]')"
  case "$engine" in
    rapidocr|glm_ocr|paddleocr_vl) ;;
    *)
      echo "ERROR: LL_OCR_ENGINE must be rapidocr, glm_ocr or paddleocr_vl (value not shown)" >&2
      return 2
      ;;
  esac
  fallback="${LL_OCR_ENGINE_FALLBACK-rapidocr}"
  fallback="$(printf '%s' "$fallback" | tr '[:upper:]' '[:lower:]')"
  case "$fallback" in
    ""|rapidocr|glm_ocr|paddleocr_vl) ;;
    *)
      echo "ERROR: LL_OCR_ENGINE_FALLBACK must be blank, rapidocr, glm_ocr or paddleocr_vl (value not shown)" >&2
      return 2
      ;;
  esac
  primary_remote=0
  case "$engine" in glm_ocr|paddleocr_vl) primary_remote=1 ;; esac
  fallback_remote=0
  case "$fallback" in glm_ocr|paddleocr_vl) fallback_remote=1 ;; esac
  remote_needed=0
  if [ "$primary_remote" = "1" ] || [ "$fallback_remote" = "1" ]; then
    remote_needed=1
  fi
  if [ "$remote_needed" = "1" ]; then
    missing=""
    [ -n "${LL_OCR_VLM_BASE_URL:-}" ] || missing="$missing LL_OCR_VLM_BASE_URL"
    [ -n "${LL_OCR_VLM_MODEL:-}" ] || missing="$missing LL_OCR_VLM_MODEL"
    missing="${missing# }"
    if [ -n "$missing" ]; then
      echo "ERROR: OCR engine glm_ocr/paddleocr_vl requires $missing (value not shown)" >&2
      return 2
    fi
    case "${LL_OCR_VLM_BASE_URL}" in
      http://*|https://*) ;;
      *)
        echo "ERROR: LL_OCR_VLM_BASE_URL must start with http:// or https:// (value not shown)" >&2
        return 2
        ;;
    esac
    if ! v11_is_local_url "${LL_OCR_VLM_BASE_URL}" && [ -z "${LL_OCR_VLM_API_KEY:-}" ]; then
      echo "ERROR: remote LL_OCR_VLM_BASE_URL requires LL_OCR_VLM_API_KEY (export from a gitignored local env file; never echo the key)" >&2
      return 2
    fi
  fi
  return 0
}

v11_dry_run_summary() {
  local mode="$1"
  echo "== DRY RUN (no containers started)"
  echo "pass=$mode suite=${SUITE:-all}"
  if [ "$mode" = "cloud-llm" ]; then
    echo "llm_style=${LL_LLM_API_STYLE:-chat_completions} llm_model=${LL_LLM_MODEL:-} llm_base_url=set llm_api_key=set"
    echo "extra_headers=$([ -n "${LL_LLM_EXTRA_HEADERS:-}" ] && echo set || echo unset) session_id=$([ -n "${LL_LLM_SESSION_ID:-}" ] && echo set || echo auto)"
  else
    echo "ocr_engine=${LL_OCR_ENGINE:-rapidocr} ocr_fallback=${LL_OCR_ENGINE_FALLBACK-rapidocr}"
    echo "ocr_base_url=$([ -n "${LL_OCR_VLM_BASE_URL:-}" ] && echo set || echo unset) ocr_model=${LL_OCR_VLM_MODEL:-} ocr_api_key=$([ -n "${LL_OCR_VLM_API_KEY:-}" ] && echo set || echo unset)"
  fi
  return 0
}
