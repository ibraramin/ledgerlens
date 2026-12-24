#!/usr/bin/env python3
"""Plan 8 delivery checks for LedgerLens.

Usage:
  python3 scripts/delivery_check.py --local [--require-clean]
  python3 scripts/delivery_check.py --live

--local  verifies the delivery artifacts, links, repository hygiene and workflow files.
         Set WALKTHROUGH_VIDEO=/path/to/walkthrough.mp4 to also verify the encoded video.
--live   verifies the public repository, GitHub Pages deployment, CI runs, release asset
         and remote tag (requires `gh` authentication and network access).

Exits 0 only when every applicable check passes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO_SLUG = "ibraramin/ledgerlens"
PAGES_URL = "https://ibraramin.github.io/ledgerlens/"
WALKTHROUGH_URL = f"https://github.com/{REPO_SLUG}/releases/download/v1.0.0/walkthrough.mp4"
TAG = "v1.0.0"

REQUIRED_FILES = [
    "README.md",
    "LICENSE",
    "CHANGELOG.md",
    "docs/ARCHITECTURE.md",
    "docs/SCHEMA.md",
    "docs/PIPELINES.md",
    "docs/PROMPTS.md",
    "docs/AI_DISCLOSURE.md",
    "docs/WALKTHROUGH.md",
    "docs/DELIVERABLES.md",
    "docs/EVALUATION.md",
    "docs/BENCHMARKS.md",
    "docs/TESTING.md",
    "docs/SECURITY.md",
    "docs/openapi.json",
    "docs/assets/architecture.dot",
    "docs/assets/architecture.svg",
    "docs/assets/architecture.png",
    "docs/assets/schema.dot",
    "docs/assets/schema.svg",
    "docs/assets/schema.png",
    "docs/assets/walkthrough-poster.jpg",
    "docs/assets/screenshots/dashboard.png",
    ".github/workflows/ci.yml",
    ".github/workflows/pages.yml",
    "scripts/delivery_check.sh",
]

LINK_DOCS = [
    "README.md",
    "docs/ARCHITECTURE.md",
    "docs/SCHEMA.md",
    "docs/PIPELINES.md",
    "docs/PROMPTS.md",
    "docs/AI_DISCLOSURE.md",
    "docs/WALKTHROUGH.md",
    "docs/DELIVERABLES.md",
    "docs/TESTING.md",
    "docs/SECURITY.md",
    "docs/EVALUATION.md",
    "docs/BENCHMARKS.md",
]

PLACEHOLDER_DOCS = [
    "README.md",
    "docs/ARCHITECTURE.md",
    "docs/SCHEMA.md",
    "docs/PIPELINES.md",
    "docs/PROMPTS.md",
    "docs/AI_DISCLOSURE.md",
    "docs/WALKTHROUGH.md",
    "docs/DELIVERABLES.md",
]

FORBIDDEN_TRACKED = [
    re.compile(r"(^|/)eval/data/"),
    # Real env files (`.env`, `.env.local`, …); `.env.example` templates are allowed.
    re.compile(r"(^|/)\.env(?!\.example$)"),
    re.compile(r"\.gguf$"),
    re.compile(r"\.onnx$"),
    re.compile(r"(^|/)node_modules/"),
    re.compile(r"^apps/web/dist"),
]

SECRET_PATTERNS = [
    r"ghp_[A-Za-z0-9]{36}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"sk-[A-Za-z0-9]{32,}",
]

REQUIRED_README_LINKS = [
    f"https://github.com/{REPO_SLUG}",
    PAGES_URL,
    WALKTHROUGH_URL,
    f"https://github.com/{REPO_SLUG}/actions/workflows/ci.yml/badge.svg",
    "LICENSE",
    "docs/AI_DISCLOSURE.md",
    "docs/PROMPTS.md",
    "docs/EVALUATION.md",
    "docs/BENCHMARKS.md",
    "docs/ARCHITECTURE.md",
    "docs/SCHEMA.md",
    "docs/DELIVERABLES.md",
]

failures: list[str] = []
passes = 0


def ok(message: str) -> None:
    global passes
    passes += 1
    print(f"PASS  {message}")


def fail(message: str) -> None:
    failures.append(message)
    print(f"FAIL  {message}")


def check(condition: bool, message: str) -> bool:
    if condition:
        ok(message)
    else:
        fail(message)
    return condition


def run(cmd: list[str], cwd: Path = ROOT, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def http_status(url: str, timeout: int = 30, read_body: bool = True) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "ledgerlens-delivery-check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            # Binary assets (e.g. the walkthrough MP4) only need the status code; avoid loading
            # the whole body into memory.
            body = resp.read() if read_body else b""
            return resp.status, body
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read() if read_body else b""


def local_checks(require_clean: bool) -> None:
    print("== local delivery checks ==")
    for rel in REQUIRED_FILES:
        path = ROOT / rel
        size = path.stat().st_size if path.is_file() else 0
        check(path.is_file() and size > 0, f"required file present and non-empty: {rel}")

    for rel in [
        "docs/assets/architecture.svg",
        "docs/assets/schema.svg",
    ]:
        path = ROOT / rel
        if path.is_file():
            check("<svg" in path.read_text(encoding="utf-8", errors="replace"), f"valid SVG root: {rel}")
    for rel in ["docs/assets/architecture.png", "docs/assets/schema.png", "docs/assets/walkthrough-poster.jpg"]:
        path = ROOT / rel
        if path.is_file():
            check(path.stat().st_size > 10_000, f"rendered image has substance: {rel} ({path.stat().st_size} bytes)")

    # --- tracked file hygiene -------------------------------------------------
    tracked = [p for p in run(["git", "ls-files"]).stdout.splitlines() if p]
    check(bool(tracked), f"git ls-files readable ({len(tracked)} files)")
    bad = [p for p in tracked if any(rx.search(p) for rx in FORBIDDEN_TRACKED)]
    check(not bad, f"no datasets/secrets/models/dist tracked ({bad[:5] if bad else 'clean'})")

    # Source/docs files that exist locally but are ignored/untracked would be missing from the
    # public repo (this is how `apps/web/src/data/` was silently dropped by a broad `data/` rule).
    ignored = run(
        [
            "git",
            "ls-files",
            "--others",
            "--ignored",
            "--exclude-standard",
            "--",
            "apps/api/ledgerlens",
            "apps/api/tests",
            "apps/api/migrations",
            "apps/web/src",
            "apps/web/e2e",
            "apps/web/scripts",
            "scripts",
            "eval",
            "docs",
        ]
    )
    ignored_src = [
        line
        for line in ignored.stdout.splitlines()
        if line
        and "__pycache__" not in line
        and not line.endswith(".pyc")
        and not line.startswith("eval/data/")
    ]
    check(
        not ignored_src,
        f"no ignored/untracked source or doc files in code dirs {ignored_src[:5] if ignored_src else ''}",
    )

    # --- secret-pattern scan on tracked text files ----------------------------
    for pattern in SECRET_PATTERNS:
        res = run(
            [
                "git",
                "grep",
                "-nEI",
                "-e",
                pattern,
                "--",
                ".",
                ":!*.lock",
                ":!package-lock.json",
            ]
        )
        hits = res.stdout.strip().splitlines()[:3] if res.stdout.strip() else []
        check(res.returncode == 1 and not hits, f"no secret pattern /{pattern[:24]}…/ in tracked files {hits if hits else ''}")

    # --- placeholders ---------------------------------------------------------
    placeholder_rx = re.compile(r"\b(TODO|TBD|FIXME)\b|lorem ipsum", re.IGNORECASE)
    for rel in PLACEHOLDER_DOCS:
        path = ROOT / rel
        if not path.is_file():
            continue
        hits = [
            f"{rel}:{i+1}"
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines())
            if placeholder_rx.search(line)
        ]
        check(not hits, f"no TODO/TBD/FIXME placeholders in {rel} {hits[:4] if hits else ''}")

    # --- local markdown links -------------------------------------------------
    link_rx = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
    html_rx = re.compile(r"(?:src|href)=\"([^\"]+)\"")
    for rel in LINK_DOCS:
        path = ROOT / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        broken: list[str] = []
        total = 0
        for target in link_rx.findall(text) + html_rx.findall(text):
            target = target.strip()
            if not target or target.startswith(("#", "http://", "https://", "mailto:", "tel:", "data:")):
                continue
            target = target.split("#", 1)[0].split("?", 1)[0]
            if not target or "{{" in target or "$" in target:
                continue
            total += 1
            clean = urllib.parse.unquote(target)
            candidates = [
                (path.parent / clean).resolve(),
                (ROOT / clean.lstrip("/")).resolve(),
            ]
            if not any(c.exists() for c in candidates):
                broken.append(target)
        check(not broken, f"local markdown links resolve in {rel} ({total} checked) {broken[:5] if broken else ''}")

    # --- README front-door requirements --------------------------------------
    readme_path = ROOT / "README.md"
    if readme_path.is_file():
        readme = readme_path.read_text(encoding="utf-8")
        for needle in REQUIRED_README_LINKS:
            check(needle in readme, f"README links/mentions: {needle}")
        stale = ["P1 walking skeleton", "lands in P8", "Status:** P1"]
        found = [s for s in stale if s in readme]
        check(not found, f"README has no stale status markers {found if found else ''}")

    # --- deliverables checklist ----------------------------------------------
    deliv_path = ROOT / "docs/DELIVERABLES.md"
    if deliv_path.is_file():
        deliv = deliv_path.read_text(encoding="utf-8")
        deliverable_rows = re.findall(r"^\|\s*[1-9]\s*\|", deliv, flags=re.MULTILINE)
        task_rows = re.findall(r"^\|\s*Task\s+[1-7]\b", deliv, flags=re.MULTILINE)
        check(len(deliverable_rows) == 9, f"DELIVERABLES.md maps exactly 9 deliverables (found {len(deliverable_rows)})")
        check(len(task_rows) == 7, f"DELIVERABLES.md maps exactly 7 brief tasks (found {len(task_rows)})")
        unchecked = re.findall(r"- \[ \]", deliv)
        check(not unchecked, f"no unchecked checkboxes in DELIVERABLES.md ({len(unchecked)} found)")

    # --- license / north-star / changelog ------------------------------------
    lic = ROOT / "LICENSE"
    if lic.is_file():
        check(lic.read_text(encoding="utf-8").startswith("MIT License"), "LICENSE is MIT for the project code")
    ns = ROOT / "docs/NORTH-STAR.md"
    if ns.is_file():
        text = ns.read_text(encoding="utf-8")
        check("Phase 0" not in text, "NORTH-STAR current stage is not stale Phase 0")
        check("confirmed" in text.lower(), "NORTH-STAR marked confirmed")
    cl = ROOT / "CHANGELOG.md"
    if cl.is_file():
        check("P8" in cl.read_text(encoding="utf-8"), "CHANGELOG has P8 delivery entry")

    # --- workflows parse and have required permissions ------------------------
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:
        fail("PyYAML unavailable: cannot validate workflow YAML")
    else:
        for rel in [".github/workflows/ci.yml", ".github/workflows/pages.yml"]:
            path = ROOT / rel
            if not path.is_file():
                continue
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                check(isinstance(data, dict) and isinstance(data.get("jobs"), dict) and bool(data["jobs"]), f"workflow YAML parses with jobs: {rel}")
            except yaml.YAMLError as exc:
                fail(f"workflow YAML invalid {rel}: {exc}")
                continue
            if rel.endswith("pages.yml") and isinstance(data, dict):
                perms = data.get("permissions") or {}
                check(perms.get("pages") == "write" and perms.get("id-token") == "write", "pages workflow has pages:write + id-token:write")
                check("deploy-pages" in path.read_text(encoding="utf-8"), "pages workflow deploys with deploy-pages")

    # --- walkthrough video ----------------------------------------------------
    poster = ROOT / "docs/assets/walkthrough-poster.jpg"
    if poster.is_file():
        check(poster.stat().st_size > 10_000, f"walkthrough poster committed ({poster.stat().st_size} bytes)")
    video = os.environ.get("WALKTHROUGH_VIDEO", "").strip()
    if video:
        vpath = Path(video)
        if check(vpath.is_file(), f"walkthrough video exists: {vpath}"):
            size_mb = vpath.stat().st_size / (1024 * 1024)
            check(0.5 < size_mb < 200, f"walkthrough video size plausible: {size_mb:.2f} MB")
            probe = run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-print_format",
                    "json",
                    "-show_format",
                    "-show_streams",
                    str(vpath),
                ],
                timeout=60,
            )
            try:
                info = json.loads(probe.stdout)
                streams = info.get("streams", [])
                kinds = {s.get("codec_type") for s in streams}
                duration = float(info.get("format", {}).get("duration", 0))
                check("video" in kinds, "walkthrough has a video stream")
                check("audio" in kinds, "walkthrough has an audio (narration) stream")
                check(60 <= duration <= 900, f"walkthrough duration 60–900 s (got {duration:.1f} s)")
            except (json.JSONDecodeError, ValueError):
                fail(f"ffprobe could not read walkthrough video: {probe.stderr[:200]}")

    if require_clean:
        status = run(["git", "status", "--porcelain"]).stdout.strip()
        check(status == "", f"working tree clean {status.splitlines()[:5] if status else ''}")


def gh_json(args: list[str]) -> object | None:
    res = run(["gh", *args], timeout=60)
    if res.returncode != 0:
        fail(f"gh {' '.join(args[:4])} failed: {res.stderr.strip()[:200]}")
        return None
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        fail(f"gh {' '.join(args[:4])} returned non-JSON")
        return None


def latest_run(workflow: str) -> dict[str, object] | None:
    data = gh_json(
        [
            "run",
            "list",
            "--repo",
            REPO_SLUG,
            "--workflow",
            workflow,
            "--branch",
            "main",
            "--limit",
            "1",
            "--json",
            "status,conclusion,headSha,url,displayTitle",
        ]
    )
    if isinstance(data, list) and data:
        return data[0]  # type: ignore[return-value]
    fail(f"no completed or in-progress {workflow} run found on main")
    return None


def live_checks() -> None:
    print("== live delivery checks ==")
    repo = gh_json(["repo", "view", REPO_SLUG, "--json", "visibility,url,homepageUrl"])
    if isinstance(repo, dict):
        check(repo.get("visibility") == "PUBLIC", f"repo is public ({repo.get('url')})")
        check("ledgerlens" in str(repo.get("homepageUrl", "")), f"repo homepage points at Pages demo ({repo.get('homepageUrl')})")

    status, body = http_status(PAGES_URL)
    html = body.decode("utf-8", errors="replace")
    check(status == 200, f"Pages index HTTP 200 (got {status})")
    check('id="root"' in html, "Pages index contains the SPA root element")
    check("http" not in html or "Content-Security-Policy" in html, "Pages index served as HTML")
    status, snapshot = http_status(PAGES_URL + "demo/snapshot.json")
    check(status == 200, f"Pages demo snapshot HTTP 200 (got {status})")
    if status == 200:
        try:
            snap = json.loads(snapshot)
            check(isinstance(snap.get("documents"), list) and len(snap["documents"]) >= 8, f"Pages snapshot has documents ({len(snap.get('documents', []))})")
        except json.JSONDecodeError:
            fail("Pages demo snapshot is not valid JSON")

    ci = latest_run("ci.yml")
    if ci:
        check(ci.get("status") == "completed" and ci.get("conclusion") == "success", f"latest CI run green: {ci.get('conclusion')} {ci.get('url')}")
        head = run(["git", "rev-parse", "HEAD"]).stdout.strip()
        check(ci.get("headSha") == head, f"latest CI run is for HEAD {head[:7]} (run sha {str(ci.get('headSha'))[:7]})")
    pages = latest_run("pages.yml")
    if pages:
        check(pages.get("status") == "completed" and pages.get("conclusion") == "success", f"latest Pages run green: {pages.get('conclusion')} {pages.get('url')}")

    rel = gh_json(["release", "view", TAG, "--repo", REPO_SLUG, "--json", "tagName,isDraft,isPrerelease,assets,url"])
    if isinstance(rel, dict):
        check(not rel.get("isDraft") and not rel.get("isPrerelease"), f"release {TAG} is published (not draft/prerelease)")
        assets = {a.get("name"): a for a in rel.get("assets", []) if isinstance(a, dict)}
        video = assets.get("walkthrough.mp4")
        if check(video is not None, "release has walkthrough.mp4 asset"):
            size = int(video.get("size", 0))  # type: ignore[union-attr]
            check(size > 500_000, f"release walkthrough.mp4 size plausible ({size} bytes)")
    vstatus, _ = http_status(WALKTHROUGH_URL, read_body=False)
    check(vstatus == 200, f"walkthrough release asset downloads HTTP 200 (got {vstatus})")

    tags = run(["git", "ls-remote", "--tags", "origin", f"refs/tags/{TAG}"]).stdout.strip()
    check(bool(tags), f"remote tag {TAG} exists")
    tag_commit = run(["git", "rev-list", "-n", "1", TAG]).stdout.strip()
    if tag_commit:
        on_main = run(["git", "merge-base", "--is-ancestor", tag_commit, "HEAD"]).returncode == 0
        check(on_main, f"tag {TAG} points to a commit on main's history ({tag_commit[:7]})")
    else:
        fail(f"local tag {TAG} not found (fetch tags to verify its target)")

    remote_main = run(["git", "ls-remote", "origin", "refs/heads/main"]).stdout.strip().split()
    local_head = run(["git", "rev-parse", "HEAD"]).stdout.strip()
    if remote_main:
        check(remote_main[0] == local_head, f"origin/main matches local HEAD {local_head[:7]}")
    else:
        fail("origin/main not found")
    status = run(["git", "status", "--porcelain"]).stdout.strip()
    check(status == "", f"working tree clean {status.splitlines()[:5] if status else ''}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--require-clean", action="store_true")
    args = parser.parse_args()

    if args.local:
        local_checks(args.require_clean)
    else:
        local_checks(args.require_clean)
        live_checks()

    print()
    if failures:
        print(f"DELIVERY CHECK FAILED ({len(failures)} failure(s), {passes} passed)")
        for item in failures:
            print(f"  - {item}")
        return 1
    print(f"DELIVERY CHECK OK ({passes} checks passed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
