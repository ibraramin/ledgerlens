# Evaluation dataset builder

`build.py` downloads **bounded, fixed, deterministic subsets** of four public Hugging
Face datasets for LedgerLens evaluation (ADR-0005, Plans 2 & 7), records license /
source / split / checksums in `eval/manifest.json`, and inspects canonical GT field
coverage. Stdlib-only Python 3.12 (no third-party dependencies).

## Sources & licenses

| Subset key | HF source | Split | License | Handling |
|---|---|---|---|---|
| `cord` | `naver-clova-ix/cord-v2` | `test` | CC-BY-4.0 | not redistributed |
| `sroie` | `jsdnrs/ICDAR2019-SROIE` | `test` | CC-BY-4.0 | not redistributed |
| `synth` | `alamgirqazi/invoice-ocr-synthetic` | `train` | CC-BY-4.0 | not redistributed |
| `confbench` | `amazon/ConfBench` | `test` | CC-BY-NC-4.0 | **eval-only, not redistributed** |

Raw files (images / PDFs / GT metadata / download log) are written under
`eval/data/<subset>/`, which is **gitignored** and must never be committed or
redistributed. Only `eval/datasets/build.py`, `eval/datasets/README.md` and the
generated `eval/manifest.json` live in git.

## Subsets

| `--subset` | Contents |
|---|---|
| `all` (default) | CORD 100 rows (all 100 test rows), SROIE 100 sampled rows, InvoiceOCR-Synth 100 sampled rows, ConfBench 25 sorted original ids × (original + 2 degradation variants) = 75 PDFs |
| `smoke` | Same four datasets, smaller fixed sizes (10 / 10 / 10 rows, ConfBench 5 originals = 15 PDFs) |
| `cord` / `sroie` / `synth` / `confbench` | A single subset at `all` sizes |

Selection is deterministic with `seed = 42` (recorded in the manifest):
sampled row indices are `sorted(random.Random(42).sample(range(split_rows), n))`.
ConfBench picks the first 25 sorted `__original.pdf` ids and, per id prefix, the first
two degradation variants present following a fixed preference list (avoids the
multi-MB archetype/custom PDFs) so the download stays bounded.

## How to run

From the repo root (python3) or from `apps/api` (uv):

```bash
python3 eval/datasets/build.py --subset all --inspect
cd apps/api && uv run python ../../eval/datasets/build.py --subset all --inspect
```

Options: `--subset all|smoke|cord|sroie|synth|confbench`, `--inspect` (print canonical
GT field coverage table), `--out-dir` (default `<repo>/eval/data`), `--manifest`
(default `<repo>/eval/manifest.json`), `--force` (ignore caches/checksums and
re-download).

## Behaviour

- Metadata comes from the Hugging Face datasets-server rows API; images/PDFs are
  fetched sequentially with a desktop User-Agent, bounded exponential-backoff retries
  on network errors / 429 / 5xx, and magic-byte validation.
- Reruns are idempotent: metadata is cached in `eval/data/<subset>/source_rows.json`
  and existing files are reused when their sha256 matches `download_log.json`. Only
  missing/corrupt files (or `--force`) trigger network downloads.
- On any unrecoverable failure the script prints `ERROR: ...` and exits non-zero
  **without** writing/updating `eval/manifest.json`.
- `eval/manifest.json` records `generated_at` (UTC), `script_version`, `seed`, and per
  subset: `source`, `license`, `license_note`, `split`, `count` (files), `documents`,
  `selection`, `files` (`path`, `bytes`, `sha256`, `kind`, `id`), `gt_file`,
  `download_log`, `gt_field_coverage` (present/total/pct per canonical field), and
  `mapping_notes` (source GT field per canonical field; absent fields are reported
  with `present=0` and excluded from downstream accuracy denominators per ADR-0005).
- The manifest reflects the most recent invocation.
