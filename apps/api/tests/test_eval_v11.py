"""Unit tests for v1.1 eval filters, preflight validation and dry-run behavior (no network)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from eval.harness.__main__ import build_parser
from eval.harness.corpus import (
    filter_docs,
    parse_corpus_filter,
    parse_doc_ids,
    select_hybrid_docs,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
PREFLIGHT = REPO_ROOT / "scripts" / "lib" / "v11_preflight.sh"
EVAL_SH = REPO_ROOT / "scripts" / "eval.sh"
COMPOSE = REPO_ROOT / "deploy" / "docker-compose.yml"


def _doc(index: int, subset: str, **extra: Any) -> dict[str, Any]:
    return {"id": f"{subset}-{index}", "subset": subset, **extra}


def _base_env(**overrides: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("LL_")}
    env.update(overrides)
    return env


def _run_preflight(env: dict[str, str], func: str) -> subprocess.CompletedProcess[str]:
    command = f'set -euo pipefail; source "{PREFLIGHT}"; {func}'
    return subprocess.run(
        ["bash", "-c", command],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_parse_corpus_filter_and_doc_ids() -> None:
    assert parse_corpus_filter("sroie, synthetic") == ["sroie", "synthetic"]
    assert parse_corpus_filter(None) == []
    assert parse_doc_ids(" sroie-1, synth-002 ") == ["sroie-1", "synth-002"]
    with pytest.raises(ValueError, match="unsupported corpus filter"):
        parse_corpus_filter("sroie,nope")


def test_filter_docs_corpus_scanned_only_and_ids() -> None:
    docs = [
        _doc(0, "sroie", kind="image"),
        _doc(1, "sroie", kind="image"),
        _doc(2, "synthetic", kind="pdf", variant="digital"),
        _doc(3, "synthetic", kind="pdf", variant="scanned_degraded_L1"),
        _doc(4, "synthetic", kind="image", variant="degraded_L0"),
        _doc(5, "synthetic", kind="image", variant="degraded_L0", expected_failure_codes=["X"]),
        _doc(6, "synthetic", kind="spreadsheet", variant="flat_table"),
        _doc(7, "synth", kind="image"),
    ]
    assert [d["id"] for d in filter_docs(docs, corpora=["sroie"])] == [
        "sroie-0",
        "sroie-1",
    ]
    # scanned_only keeps public docs unchanged and trims synthetic to the 2 scanned core docs.
    assert [d["id"] for d in filter_docs(docs, scanned_only=True)] == [
        "sroie-0",
        "sroie-1",
        "synthetic-3",
        "synthetic-4",
        "synth-7",
    ]
    assert [
        d["id"] for d in filter_docs(docs, corpora=["sroie", "synthetic"], scanned_only=True)
    ] == ["sroie-0", "sroie-1", "synthetic-3", "synthetic-4"]
    assert [d["id"] for d in filter_docs(docs, doc_ids=["synthetic-4", "sroie-0"])] == [
        "sroie-0",
        "synthetic-4",
    ]


def test_hybrid_sample_filter_keeps_pre_registered_subset() -> None:
    docs = (
        [_doc(i, "cord") for i in range(40)]
        + [_doc(i, "sroie") for i in range(40)]
        + [_doc(i, "synth") for i in range(40)]
    )
    full_sample = select_hybrid_docs(docs, seed=42)
    sroie_sample = filter_docs(full_sample, corpora=["sroie"])
    assert len(sroie_sample) == 30
    assert {str(d["id"]) for d in sroie_sample} <= {str(d["id"]) for d in full_sample}
    # Selection is deterministic for a repeated seed.
    again = filter_docs(select_hybrid_docs(docs, seed=42), corpora=["sroie"])
    assert [d["id"] for d in sroie_sample] == [d["id"] for d in again]


def test_run_parser_accepts_v11_filter_flags() -> None:
    args = build_parser().parse_args(
        [
            "run",
            "--suite",
            "all",
            "--hybrid-sample",
            "--corpus",
            "sroie,synthetic",
            "--scanned-only",
            "--docs",
            "sroie-1",
            "--limit",
            "5",
            "--out",
            "/tmp/x.json",
        ]
    )
    assert args.corpus == "sroie,synthetic"
    assert args.scanned_only is True
    assert args.docs == "sroie-1"
    assert args.limit == 5


def test_preflight_cloud_requires_key_and_hides_values() -> None:
    secret_header = '{"X-Api-Key":"header-SECRET-value"}'
    base = {
        "LL_LLM_BASE_URL": "https://cloud.example.test/v1",
        "LL_LLM_MODEL": "model-test",
        "LL_LLM_EXTRA_HEADERS": secret_header,
    }
    missing = _run_preflight(_base_env(**base), "v11_check_cloud_llm_env")
    assert missing.returncode != 0
    assert "LL_LLM_API_KEY" in missing.stderr
    assert "header-SECRET-value" not in missing.stdout + missing.stderr
    assert "cloud.example.test" not in missing.stdout + missing.stderr

    ok = _run_preflight(
        _base_env(**base, LL_LLM_API_KEY="sk-SECRET-key", LL_LLM_API_STYLE="responses"),
        "v11_check_cloud_llm_env",
    )
    assert ok.returncode == 0, ok.stderr
    assert "sk-SECRET-key" not in ok.stdout + ok.stderr

    bad_style = _run_preflight(
        _base_env(**base, LL_LLM_API_KEY="sk-SECRET-key", LL_LLM_API_STYLE="bogus"),
        "v11_check_cloud_llm_env",
    )
    assert bad_style.returncode != 0
    assert "LL_LLM_API_STYLE" in bad_style.stderr
    assert "bogus" not in bad_style.stderr

    bad_headers = _run_preflight(
        _base_env(
            **{
                **base,
                "LL_LLM_API_KEY": "sk-SECRET-key",
                "LL_LLM_EXTRA_HEADERS": '{"X-Api-Key": "broken"',
            }
        ),
        "v11_check_cloud_llm_env",
    )
    assert bad_headers.returncode != 0
    assert "LL_LLM_EXTRA_HEADERS" in bad_headers.stderr
    assert "broken" not in bad_headers.stdout + bad_headers.stderr


def test_preflight_ocr_remote_requires_config_and_key() -> None:
    local = _run_preflight(
        _base_env(
            LL_OCR_ENGINE="glm_ocr",
            LL_OCR_VLM_BASE_URL="http://127.0.0.1:8082/v1",
            LL_OCR_VLM_MODEL="glm-ocr",
            LL_OCR_ENGINE_FALLBACK="",
        ),
        "v11_check_ocr_env",
    )
    assert local.returncode == 0, local.stderr

    missing_key = _run_preflight(
        _base_env(
            LL_OCR_ENGINE="paddleocr_vl",
            LL_OCR_VLM_BASE_URL="https://vision.example.test/v1",
            LL_OCR_VLM_MODEL="paddle-vl",
        ),
        "v11_check_ocr_env",
    )
    assert missing_key.returncode != 0
    assert "LL_OCR_VLM_API_KEY" in missing_key.stderr
    assert "vision.example.test" not in missing_key.stdout + missing_key.stderr

    missing_model = _run_preflight(
        _base_env(LL_OCR_ENGINE="glm_ocr", LL_OCR_VLM_BASE_URL="http://127.0.0.1:8082/v1"),
        "v11_check_ocr_env",
    )
    assert missing_model.returncode != 0
    assert "LL_OCR_VLM_MODEL" in missing_model.stderr

    rapid = _run_preflight(_base_env(LL_OCR_ENGINE="rapidocr"), "v11_check_ocr_env")
    assert rapid.returncode == 0, rapid.stderr

    remote_fallback = _run_preflight(
        _base_env(LL_OCR_ENGINE="rapidocr", LL_OCR_ENGINE_FALLBACK="glm_ocr"),
        "v11_check_ocr_env",
    )
    assert remote_fallback.returncode != 0
    assert "LL_OCR_VLM_BASE_URL" in remote_fallback.stderr


def _write_env(path: Path, values: dict[str, str]) -> None:
    lines = [f"{key}={value}" for key, value in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _run_eval_sh(env_file: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "scripts/eval.sh", *args],
        cwd=REPO_ROOT,
        env=_base_env(LL_EVAL_ENV_FILE=str(env_file)),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_eval_sh_cloud_dry_run_fails_fast_without_key_and_never_prints_secrets(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / "cloud.env"
    base_values = {
        "POSTGRES_PASSWORD": "postgres-test",
        "LL_ADMIN_EMAIL": "admin@ledgerlens.local",
        "LL_ADMIN_PASSWORD": "admin-test-password",
        "LL_LLM_BASE_URL": "https://cloud.example.test/v1",
        "LL_LLM_MODEL": "model-test",
        "LL_LLM_API_STYLE": "responses",
        "LL_LLM_EXTRA_HEADERS": '\'{"X-Api-Key":"header-SECRET"}\'',
        "LL_LLM_SESSION_ID": "sess-SECRET",
    }
    _write_env(
        env_file,
        {
            **base_values,
            "LL_LLM_API_KEY": "sk-SECRET-key",
        },
    )
    ok = _run_eval_sh(env_file, "--suite", "all", "--cloud-llm", "--dry-run")
    assert ok.returncode == 0, ok.stderr
    combined = ok.stdout + ok.stderr
    assert "pass=cloud-llm" in ok.stdout
    assert "sk-SECRET-key" not in combined
    assert "header-SECRET" not in combined
    assert "sess-SECRET" not in combined
    assert "cloud.example.test" not in combined

    _write_env(env_file, base_values)
    missing = _run_eval_sh(env_file, "--suite", "all", "--cloud-llm", "--dry-run")
    assert missing.returncode != 0
    assert "LL_LLM_API_KEY" in missing.stderr
    assert "header-SECRET" not in missing.stdout + missing.stderr
    assert "sess-SECRET" not in missing.stdout + missing.stderr


def test_eval_sh_ocr_dry_run_validates_remote_key_and_redacts(tmp_path: Path) -> None:
    env_file = tmp_path / "ocr.env"
    values = {
        "POSTGRES_PASSWORD": "postgres-test",
        "LL_ADMIN_PASSWORD": "admin-test-password",
        "LL_OCR_ENGINE": "glm_ocr",
        "LL_OCR_ENGINE_FALLBACK": "",
        "LL_OCR_VLM_BASE_URL": "https://vision.example.test/v1",
        "LL_OCR_VLM_MODEL": "glm-ocr",
    }
    _write_env(env_file, values)
    missing = _run_eval_sh(
        env_file,
        "--suite",
        "all",
        "--corpus",
        "sroie,synthetic",
        "--scanned-only",
        "--ocr-pass",
        "--dry-run",
    )
    assert missing.returncode != 0
    assert "LL_OCR_VLM_API_KEY" in missing.stderr
    assert "vision.example.test" not in missing.stdout + missing.stderr

    _write_env(env_file, {**values, "LL_OCR_VLM_API_KEY": "ocr-SECRET-key"})
    ok = _run_eval_sh(
        env_file,
        "--suite",
        "all",
        "--corpus",
        "sroie,synthetic",
        "--scanned-only",
        "--ocr-pass",
        "--dry-run",
    )
    assert ok.returncode == 0, ok.stderr
    combined = ok.stdout + ok.stderr
    assert "pass=ocr" in ok.stdout
    assert "ocr_engine=glm_ocr ocr_fallback=" in ok.stdout
    assert "ocr-SECRET-key" not in combined
    assert "vision.example.test" not in combined
    assert "scanned_only=1" in ok.stdout


def test_eval_sh_rejects_conflicting_pass_flags(tmp_path: Path) -> None:
    env_file = tmp_path / "env"
    _write_env(
        env_file,
        {"POSTGRES_PASSWORD": "x", "LL_ADMIN_PASSWORD": "y"},
    )
    result = _run_eval_sh(env_file, "--suite", "all", "--cloud-llm", "--ocr-pass")
    assert result.returncode != 0
    assert "mutually exclusive" in result.stderr


def _extract_shell_function(source: str, name: str) -> str:
    lines = source.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{name}() {{"))
    for end in range(start + 1, len(lines)):
        if lines[end] == "}":
            return "\n".join(lines[start : end + 1])
    raise AssertionError(f"unterminated shell function {name}")


@pytest.mark.parametrize(
    ("mode", "service_name"),
    [("hybrid", "worker-llm"), ("cloud", "worker-llm"), ("ocr", "worker")],
)
def test_eval_override_keeps_password_unexpanded_and_compose_interpolates_it(
    tmp_path: Path, mode: str, service_name: str
) -> None:
    source = EVAL_SH.read_text(encoding="utf-8")
    assert 'chmod 600 "$override"' in source
    assert 'rm -f "$TMP_DIR"/compose-*.yml' in source
    sentinel = "SENTINEL-PASSWORD-9f3c7a"
    tmp_dir = tmp_path / "tmpdir"
    tmp_dir.mkdir()
    script = (
        "set -euo pipefail\n"
        f"{_extract_shell_function(source, 'write_override')}\n"
        f'TMP_DIR="{tmp_dir}"\n'
        'FASTEMBED_DIR="/nonexistent-fastembed-cache"\n'
        f'override="$(write_override {mode})"\n'
        'printf "%s" "$override"\n'
    )
    result = subprocess.run(
        ["bash", "-c", script],
        env=_base_env(
            POSTGRES_PASSWORD=sentinel,
            POSTGRES_USER="ledgerlens",
            POSTGRES_DB="ledgerlens",
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    override = Path(result.stdout.strip())
    assert override == tmp_dir / f"compose-{mode}.yml"
    assert override.is_file()
    assert override.stat().st_mode & 0o777 == 0o600
    text = override.read_text(encoding="utf-8")
    assert sentinel not in text
    assert "${POSTGRES_PASSWORD}" in text
    assert 'LL_OCR_PREPROCESS: "true"' in text  # intentional heredoc expansion preserved

    empty_env = tmp_path / "empty.env"
    empty_env.write_text("", encoding="utf-8")
    config = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            str(empty_env),
            "-f",
            str(COMPOSE),
            "-f",
            str(override),
            "config",
            "--format",
            "json",
        ],
        env=_base_env(
            POSTGRES_PASSWORD=sentinel,
            POSTGRES_USER="ledgerlens",
            POSTGRES_DB="ledgerlens",
            LL_JWT_SECRET="test-jwt-secret",
            LL_ADMIN_PASSWORD="test-admin-password",
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert config.returncode == 0, "docker compose config failed"
    services = json.loads(config.stdout)["services"]
    database_url = services[service_name]["environment"]["LL_DATABASE_URL"]
    assert sentinel in database_url
    assert "${POSTGRES_PASSWORD}" not in database_url


def test_compose_passes_through_v11_env_vars() -> None:
    text = COMPOSE.read_text(encoding="utf-8")
    for name in (
        "LL_LLM_API_STYLE",
        "LL_LLM_EXTRA_HEADERS",
        "LL_LLM_SESSION_ID",
        "LL_OCR_ENGINE",
        "LL_OCR_ENGINE_FALLBACK",
        "LL_OCR_VLM_BASE_URL",
        "LL_OCR_VLM_MODEL",
        "LL_OCR_VLM_API_KEY",
    ):
        assert f"{name}:" in text or f"{name}: $" in text or f"${{{name}" in text, name
    # Blank fallback must stay blank (disable) rather than silently defaulting to rapidocr.
    assert "${LL_OCR_ENGINE_FALLBACK-rapidocr}" in text
