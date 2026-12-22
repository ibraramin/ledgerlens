# LedgerLens — AI-Powered Document Intelligence System

> Turn messy PDFs, scans, images, spreadsheets and CSVs into validated, searchable, auditable
> ledger data — locally, fast, with measured accuracy.

**Status:** P1 walking skeleton + P2 ingestion/parsing + P3 extraction tiers/validation/corrections
complete: local deterministic extraction + Qwen3-4B via llama.cpp (auto fusion, evidence gate),
full §8 validation rule registry, duplicate detection, versioned corrections/reprocess/approve/history,
prompt-injection defenses, 208 backend tests. Next: P4 search/reconciliation/exports. Full README
(quickstart, architecture, metrics, demo link, walkthrough) lands in P8.

**Local models (Plan 3):** `bash scripts/setup_models.sh --all` (~6 GB into `~/models/ledgerlens`,
never committed) then `bash scripts/start_llm.sh` (llama-server on 127.0.0.1:8081). Without the LLM
the deterministic tier still completes every document (warnings note the fallback).

- Brief: `docs/brief/Ai Engineer Task 1.3.pdf`
- North star: `docs/NORTH-STAR.md`
- Spec: `docs/specs/001-ledgerlens.md`
- Roadmap: `docs/plans/00-master-roadmap.md`
- ADRs: `docs/adr/`
