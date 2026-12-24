"""CLI entry point: ``python -m eval.harness run|merge|--check-report``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from eval.harness.charts import render_charts
from eval.harness.corpus import (
    SUITES,
    filter_docs,
    load_corpus,
    parse_corpus_filter,
    parse_doc_ids,
    select_hybrid_docs,
)
from eval.harness.report import (
    check_results_block,
    load_report,
    merge_reports,
    render_results_block,
    replace_results_block,
    write_summary,
)
from eval.harness.runner import run_eval


def _cmd_run(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    docs = load_corpus(repo_root, args.suite)
    if args.hybrid_sample:
        docs = select_hybrid_docs(docs, seed=args.seed)
    filters: dict[str, object] = {}
    try:
        corpora = parse_corpus_filter(args.corpus) if args.corpus else []
        doc_ids = parse_doc_ids(args.docs) if args.docs else []
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if corpora:
        filters["corpus"] = corpora
    if args.scanned_only:
        filters["scanned_only"] = True
    if doc_ids:
        filters["docs"] = doc_ids
    if filters:
        docs = filter_docs(
            docs,
            corpora=corpora or None,
            scanned_only=bool(args.scanned_only),
            doc_ids=doc_ids or None,
        )
        if not docs:
            print(
                "ERROR: selection filters matched 0 documents "
                f"({json.dumps(filters, sort_keys=True)})",
                file=sys.stderr,
            )
            return 2
    if args.limit:
        filters["limit"] = args.limit
        docs = docs[: args.limit]
    search_path = Path(args.search_queries).resolve() if args.search_queries else None
    raw = run_eval(
        repo_root=repo_root,
        docs=docs,
        api_base=args.api,
        token=args.token,
        mode=args.mode,
        suite=args.suite,
        seed=args.seed,
        batch_prefix=args.batch_prefix,
        document_timeout_s=args.timeout,
        wait_workers=args.wait_workers,
        search_queries_path=search_path,
        include_history=not args.no_history,
    )
    raw["hybrid_sample"] = bool(args.hybrid_sample)
    if filters:
        raw["filters"] = filters
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(raw, indent=2, default=str) + "\n", encoding="utf-8")
    print(
        f"EVAL RUN mode={raw['mode']} docs={len(docs)} completed={len(raw['results'])} "
        f"failures={len(raw['failures'])} expected_failures={len(raw['expected_failures'])}",
        flush=True,
    )
    if raw["failures"]:
        print(
            f"ERROR: {len(raw['failures'])} unexpected document failures; see {out}",
            file=sys.stderr,
        )
        return 1
    print("EVAL RUN OK", flush=True)
    return 0


def _cmd_merge(args: argparse.Namespace) -> int:
    det_raw = load_report(Path(args.deterministic))
    hyb_raw = load_report(Path(args.hybrid)) if args.hybrid else None
    report = merge_reports(det_raw, hyb_raw)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    if args.latest:
        latest = Path(args.latest)
        latest.parent.mkdir(parents=True, exist_ok=True)
        latest.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    if args.summary:
        write_summary(report, Path(args.summary))
    if args.charts_dir:
        paths = render_charts(report, Path(args.charts_dir))
        for name, path in paths.items():
            print(f"chart {name}: {path}")
    if args.doc:
        doc_path = Path(args.doc)
        if not doc_path.exists():
            print(
                f"ERROR: {doc_path} does not exist; create it with result markers first",
                file=sys.stderr,
            )
            return 2
        doc_text = doc_path.read_text(encoding="utf-8")
        block = render_results_block(report)
        doc_path.write_text(replace_results_block(doc_text, block), encoding="utf-8")
    print(f"EVAL MERGE OK -> {out_path}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    report = load_report(Path(args.check_report))
    doc_path = Path(args.doc)
    if not check_results_block(doc_path, report):
        print(
            f"EVAL CHECK FAILED: results block in {doc_path} does not match {args.check_report}",
            file=sys.stderr,
        )
        return 1
    print(f"EVAL CHECK OK: {doc_path} results block matches {args.check_report}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the harness against a live API")
    run.add_argument("--suite", choices=SUITES, default="all")
    run.add_argument("--mode", choices=("deterministic", "hybrid"), default="deterministic")
    run.add_argument("--api", default="http://127.0.0.1:8000")
    run.add_argument("--token", default=os.environ.get("LL_EVAL_TOKEN", ""))
    run.add_argument("--out", required=True)
    run.add_argument("--repo-root", default=".")
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--hybrid-sample", action="store_true")
    run.add_argument("--limit", type=int, default=0)
    run.add_argument(
        "--corpus",
        default=None,
        help="comma-separated subset filter (cord,sroie,synth,confbench,synthetic); "
        "applied after --hybrid-sample",
    )
    run.add_argument(
        "--docs",
        default=None,
        help="comma-separated document IDs to keep (applied after --hybrid-sample)",
    )
    run.add_argument(
        "--scanned-only",
        action="store_true",
        help="keep synthetic scanned/degraded invoices only (public subsets unchanged)",
    )
    run.add_argument("--search-queries", default=None)
    run.add_argument("--timeout", type=float, default=600.0)
    run.add_argument("--wait-workers", type=int, default=16)
    run.add_argument("--batch-prefix", default="eval")
    run.add_argument("--no-history", action="store_true")
    run.set_defaults(func=_cmd_run)

    merge = sub.add_parser("merge", help="merge raw runs, charts, and rendered docs block")
    merge.add_argument("--deterministic", required=True)
    merge.add_argument("--hybrid", default=None)
    merge.add_argument("--out", required=True)
    merge.add_argument("--latest", default=None)
    merge.add_argument("--summary", default=None)
    merge.add_argument("--doc", default=None)
    merge.add_argument("--charts-dir", default=None)
    merge.set_defaults(func=_cmd_merge)

    check = sub.add_parser("check", help="verify docs results block matches a report")
    check.add_argument("--check-report", required=True)
    check.add_argument("--doc", required=True)
    check.set_defaults(func=_cmd_check)

    # Backwards-compatible flag form: `--check-report report --doc docs/EVALUATION.md`.
    alt = sub.add_parser("check-report", help=argparse.SUPPRESS)
    alt.add_argument("--check-report", required=True)
    alt.add_argument("--doc", required=True)
    alt.add_argument("--check", action="store_true", help="acknowledge check mode")
    alt.set_defaults(func=_cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if (
        argv
        and argv[0] not in ("run", "merge", "check", "check-report")
        and "--check-report" in argv
    ):
        # Top-level form used in the plan DoD.
        argv = ["check-report", *argv]
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is _cmd_run and not args.token:
        parser.error("--token or LL_EVAL_TOKEN is required")
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
