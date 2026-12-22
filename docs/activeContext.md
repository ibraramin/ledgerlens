# Active Context (rolling memory)

## Current task
**P0 planning done — awaiting founder go-ahead for P1 (walking skeleton).**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main) · Brief: `docs/brief/Ai Engineer Task 1.3.pdf`
- Deadline: **2026-12-27** · North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Master roadmap: `docs/plans/00-master-roadmap.md`

## Recent decisions (latest first)
- 2026-12-22: Planning pack written (ADR-0001..0005, roadmap, Plans 1–8). V1 = thin end-to-end slice.
- 2026-12-22: Offline stack: RapidOCR ONNX + Qwen3-4B-Instruct-2507 Q4 via llama.cpp + embeddinggemma/fastembed + ParadeDB (pgvector+BM25). Vite React SPA; GH Pages snapshot demo.
- 2026-12-22: Datasets: CORD-v2 test, SROIE, InvoiceOCR-Synth, Amazon ConfBench subset (eval-only), synthetic suite (PDF↔XLSX pairs, anomalies, 1000-page stress).

## In progress
- nothing (planning session ends here).

## Next (in order)
1. P1 walking skeleton (`docs/plans/01-walking-skeleton.md`) — fresh session.
2. P2 ingestion/parsing + dataset download kickoff.
3. P3 local LLM + validation + corrections.
4. P4 search + reconcile + exports.
5. P5 frontend full product + demo snapshot.
6. P6 security/reliability/perf hardening.
7. P7 evaluation + benchmarks.
8. P8 delivery (docs, public repo, Pages demo, walkthrough, final gates).

## Blockers / holds
- Founder approval of plan.
- Pending founder inputs: north-star OK, repo name `ibraramin/ledgerlens` OK?, walkthrough recording method.
