from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    ocr_engine: str = "rapidocr"

    # --- extraction tiers / local LLM (Plan 3) --------------------------------
    extraction_mode: str = "auto"  # auto | always | never
    llm_base_url: str = "http://127.0.0.1:8081/v1"
    llm_model: str = "qwen3-4b-instruct-2507"
    llm_api_key: str | None = None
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
