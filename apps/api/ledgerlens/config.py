import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LLM_API_STYLES = ("chat_completions", "responses")
OCR_ENGINE_NAMES = ("rapidocr", "glm_ocr", "paddleocr_vl")


def normalize_ocr_engine(value: object) -> str:
    """Return a supported OCR engine; unknown/blank values fall back to rapidocr."""
    name = str(value or "").strip().lower()
    return name if name in OCR_ENGINE_NAMES else "rapidocr"


def normalize_ocr_engine_fallback(value: object) -> str:
    """Return a fallback engine; blank disables fallback, unknown falls back to rapidocr."""
    name = str(value or "").strip().lower()
    if not name:
        return ""
    return name if name in OCR_ENGINE_NAMES else "rapidocr"


def normalize_llm_api_style(value: object) -> str:
    """Return a supported API style; unknown/blank values fall back to chat_completions."""
    style = str(value or "").strip().lower()
    return style if style in LLM_API_STYLES else "chat_completions"


def parse_llm_extra_headers(raw: str | None) -> dict[str, str]:
    """Parse ``LL_LLM_EXTRA_HEADERS`` (JSON object) defensively; never raises."""
    if not raw or not str(raw).strip():
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    headers: dict[str, str] = {}
    for key, value in parsed.items():
        if not isinstance(key, str):
            continue
        name = key.strip()
        if not name or "\r" in name or "\n" in name:
            continue
        if isinstance(value, (str, int, float, bool)):
            text = str(value)
            if "\r" in text or "\n" in text:
                continue
            headers[name] = text
    return headers


def llm_endpoint_host(base_url: str) -> str:
    """Hostname only (no scheme, credentials, port or path); blank when unparseable."""
    try:
        return urlsplit((base_url or "").strip()).hostname or ""
    except ValueError:
        return ""


class Settings(BaseSettings):
    """Runtime configuration. All variables use the ``LL_`` prefix."""

    model_config = SettingsConfigDict(env_prefix="LL_", env_file=".env", extra="ignore")

    app_name: str = "LedgerLens"
    version: str = "0.2.0"
    environment: str = "development"
    database_url: str = (
        "postgresql+psycopg://ledgerlens:ledgerlens@localhost:5433/ledgerlens"
    )
    redis_url: str = "redis://localhost:6380/0"
    storage_dir: Path = Path("./data/blobs")
    max_upload_mb: int = 100
    max_files_per_request: int = 50
    cors_origins: list[str] = ["http://localhost:8088", "http://localhost:5173"]
    celery_eager: bool = False
    log_level: str = "INFO"
    log_json: bool = False

    # --- security / auth (Plan 6) --------------------------------------------
    # Auth is secure-by-default; local demo/test bypass requires an explicit env flag.
    auth_disabled: bool = False
    jwt_secret: str = ""  # when empty an ephemeral secret is generated (restart invalidates tokens)
    jwt_algorithm: str = "HS256"
    access_token_ttl_s: int = 900
    refresh_token_ttl_s: int = 7 * 86_400
    admin_email: str | None = None
    admin_password: str | None = None
    admin_display_name: str | None = None
    metrics_token: str | None = None

    # --- rate limiting (Plan 6) ------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_default_per_min: int = 120
    rate_limit_upload_per_min: int = 20
    rate_limit_login_per_min: int = 10
    rate_limit_window_s: int = 60
    rate_limit_trust_proxy: bool = True

    # --- reliability / recovery (Plan 6) ----------------------------------------
    stale_claim_timeout_s: float = 900.0
    recovery_interval_s: int = 60
    orphan_grace_s: float = 3600.0
    task_hard_time_limit_s: int = 660
    task_max_retries: int = 2
    task_retry_base_s: float = 2.0
    task_retry_max_s: float = 30.0
    llm_queue_enabled: bool = False
    llm_queue_name: str = "llm"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout_s: int = 30
    db_statement_timeout_ms: int = 15_000

    # --- ingestion / parsing limits (Plan 2) ---------------------------------
    max_pdf_pages: int = 1000
    max_image_pixels: int = 80_000_000
    max_image_frames: int = 100
    max_columns_per_sheet: int = 256
    max_sheets: int = 50
    max_rows_per_sheet: int = 10_000
    max_cells_per_sheet: int = 200_000
    max_merged_ranges: int = 5_000
    max_total_image_pixels: int = 160_000_000
    max_xlsx_uncompressed_mb: int = 100
    max_zip_entries: int = 5_000
    max_zip_ratio: int = 200
    max_records_per_document: int = 500

    # --- processing budgets / OCR (Plan 2) -----------------------------------
    document_timeout_s: float = 600.0
    ocr_page_timeout_s: float = 60.0
    ocr_workers: int = 4
    ocr_worker_threads: int = 2
    ocr_render_dpi: int = 150
    ocr_max_render_pixels: int = 20_000_000
    ocr_preprocess: bool = True
    ocr_min_text_chars: int = 25
    ocr_min_width_px: int = 1000
    ocr_engine: str = "rapidocr"  # rapidocr | glm_ocr | paddleocr_vl
    ocr_engine_fallback: str = "rapidocr"  # blank disables per-page fallback
    ocr_vlm_base_url: str = ""
    ocr_vlm_model: str = ""
    ocr_vlm_api_key: str = ""
    ocr_vlm_timeout_s: float = 90.0
    ocr_vlm_max_retries: int = 1
    ocr_vlm_prompt_version: str = "vlm-direct-v1"

    # --- extraction tiers / local LLM (Plan 3) --------------------------------
    extraction_mode: str = "auto"  # auto | always | never
    llm_base_url: str = "http://127.0.0.1:8081/v1"
    llm_model: str = "qwen3-4b-instruct-2507"
    llm_api_key: str | None = None
    llm_api_style: str = "chat_completions"  # chat_completions | responses
    llm_extra_headers: str = "{}"  # JSON object; invalid values fall back to {}
    llm_session_id: str | None = None  # blank -> generated per provider instance
    # Read from LL_SETTINGS_ENC_KEY (no LL_LLM_ prefix); encrypts UI-stored API keys.
    llm_settings_enc_key: str = Field(
        default="",
        validation_alias=AliasChoices("LL_SETTINGS_ENC_KEY", "llm_settings_enc_key"),
    )
    llm_timeout_s: float = 60.0
    llm_total_budget_s: float = 90.0
    llm_max_retries: int = 1
    llm_max_tokens: int = 1536
    llm_context_tokens: int = 4096
    llm_max_chunks: int = 4
    llm_prompt_version: str = "extract-invoice-v1"
    llm_prompt_overhead_tokens: int = 700
    llm_ocr_share_threshold: float = 0.5
    llm_min_core_coverage: int = 4  # core fields: number, date, supplier, currency, total

    # --- validation engine thresholds (Plan 3) --------------------------------
    validation_abs_tol: float = 0.02
    validation_rel_tol: float = 0.001
    low_confidence_threshold: float = 0.70
    low_ocr_quality_threshold: float = 0.60
    low_ocr_mean_conf_threshold: float = 0.60
    unreadable_page_min_chars: int = 10
    date_max_future_days: int = 30
    date_min_year: int = 2000
    duplicate_supplier_similarity: float = 0.85
    max_line_items: int = 500

    # --- indexing / embeddings (Plan 4) ---------------------------------------
    chunk_max_tokens: int = 400
    chunk_overlap_tokens: int = 60
    embeddings_provider: str = "fastembed"  # fastembed | hash
    embeddings_model: str = "google/embeddinggemma-300m"
    embeddings_dim: int = 768
    embeddings_cache_dir: Path = Path.home() / "models" / "ledgerlens" / "fastembed"
    embeddings_batch_size: int = 16
    embeddings_hash_fallback: bool = True
    reranker_model: str = "BAAI/bge-reranker-base"
    reranker_provider: str = "fastembed"  # fastembed | lexical
    reranker_top_k: int = 25
    reranker_lexical_fallback: bool = True

    # --- search / reconciliation (Plan 4) -------------------------------------
    search_default_limit: int = 20
    search_max_limit: int = 100
    search_candidate_limit: int = 500
    rrf_k: int = 60
    hnsw_ef_search: int = 64
    reconciliation_supplier_threshold: float = 0.85
    stats_cache_ttl_s: int = 30
    page_image_default_dpi: int = 150
    page_image_max_dpi: int = 200
    sse_heartbeat_s: float = 15.0

    @field_validator("ocr_engine", mode="before")
    @classmethod
    def _normalize_ocr_engine(cls, value: object) -> str:
        return normalize_ocr_engine(value)

    @field_validator("ocr_engine_fallback", mode="before")
    @classmethod
    def _normalize_ocr_engine_fallback(cls, value: object) -> str:
        return normalize_ocr_engine_fallback(value)


@lru_cache
def get_settings() -> Settings:
    return Settings()
