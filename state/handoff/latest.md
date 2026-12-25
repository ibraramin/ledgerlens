# Session handoff — 2026-12-26 (Windows Tier B merged locally; Wine/Bottles pwsh attempt BLOCKED and recorded)

## Objective (this session)
Verify the Tier B signpost against the repo, then — on founder approval ("Either use bottles or
wine in this system") — attempt a PowerShell check under Bottles/Wine on this Linux host, and on
BLOCKED record it. Outcome: signpost confirmed exact; pwsh 7.7.1 (.NET 11) could not start under
Wine 11.23 or Bottles 67.12, so no `.ps1` was parsed/executed; founder chose accept-BLOCKED over a
pwsh 7.4 retry or Linux-pwsh parse. Docs/state commit records this; phase stays **P8-complete**,
tag `v1.0.0` untouched, ADR-0007 stays **proposed**, Tier B remains **UNVERIFIED**.

## Phase / plan
- Phase: **P8-complete** · Plan: `docs/plans/09-windows-tierc.md` (Tier B B1+B2+B4 done and merged
  locally to `main` @ `1b832a4`; B3/B5/B6 deferred to a founder Windows host).
- Repo `/home/shafin/projects/ledgerlens`, `main` ahead of `origin/main` by 7 (+ this commit),
  **not pushed**; branch `feat/windows-tierb` kept @ `c767ee5`.
- Wine attempt (2026-12-26): Bottles 67.12 bottle `tierb-pwsh` + plain Wine 11.23 prefix at
  `/var/tmp/opencode/tierb-wine/`; official pwsh 7.7.1 win-x64 zip sha256
  `8f4c3878c8da9a5a599c23294fd585ab3c4269a4ec140cf18b7904cdca132a48`. pwsh.exe failed to start
  (`System.Runtime.dll` load failure rc=35 under Wine despite DLL visible in prefix; >90 s hang
  rc=124 under Bottles). No script parsed or executed; repo untouched by the attempt.

## Decisions made (append-only; full list in `state/session-state.json`)
- Founder approved Bottles-or-Wine on this system for the PowerShell check; Docker Desktop and
  CUDA `llama-server.exe` cannot be verified under Wine in any case, so B3/B6 stay open.
- On BLOCKED, founder chose **accept BLOCKED, record it** — no pwsh 7.4/.NET 8 retry and no
  Linux-pwsh AST parse without fresh approval. Do not re-attempt Wine pwsh without new evidence.
- Recording scope = docs/state only (`docs/WINDOWS.md`, `CHANGELOG.md`, `docs/activeContext.md`,
  `state/session-state.json`, this handoff); no ps1/code/CI/ADR/NORTH-STAR changes.

## Risks / open questions
- **B3/B6 pending on a founder Windows host** — Docker Desktop needed for compose verification
  (`windows-latest` Docker runs Windows containers only); pin Windows llama.cpp/cudart zip sha256
  before B6. ADR-0007 stays proposed until Tier B verification passes on Windows.
- **PowerShell AST parse still undone**: native Linux `pwsh` absent; Wine-launched `pwsh.exe`
  7.7.1 failed at .NET startup before parsing. ps1 scripts remain unparsed/unrun, labelled
  unverified in ps1 headers + `docs/WINDOWS.md`.
- **7+ local commits unpushed** on `main` (push needs founder say-so).

## Blockers
- **None for this burst.** B3/B6 host pending is a **next action**, not a blocker.
- Panel: R1/R2/Q1/Q2 all APPROVED, zero unresolved blocking findings. Screenshot gate: **N/A**
  (no UI change). No Windows runtime used — Wine is not Windows.

## Next actions (ordered, first action explicit)
1. **B3/B6 host verification checklist in `docs/WINDOWS.md`** on a founder Windows host with
   Docker Desktop (pin Windows zip sha256 before B6; record results; update unverified labels /
   ADR-0007 only after real verification).
2. Optional on founder say-so: push `main` to origin; strip `input`/`ctx` echo in the global
   validation handler; B5 `windows-latest` CI authoring only (never claim compose runs there).

## Uncommitted files
- This docs/state commit on `main` (on top of `1b832a4`): `docs/WINDOWS.md`, `CHANGELOG.md`,
  `docs/activeContext.md`, `state/session-state.json`, `state/handoff/latest.md` — **no code,
  script, or test edits**.
- Gate/attempt logs outside the repo: `/var/tmp/opencode/tierb-wine/` (never commit).

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| Signpost state exact | `git status/log` in repo; `python3 -m json.tool state/session-state.json` | clean `main@1b832a4`, ahead 7; JSON valid (81 decisions/28 risks/18 next/56 artifacts at signpost) |
| Wine/Bottles attempt BLOCKED | `/var/tmp/opencode/tierb-wine/REPORT.md`; logs `17-plain-wine-pwsh-cdrive.log` (`System.Runtime.dll`, `pwsh_rc=35`), `11/12/13` (Bottles hang rc=124), `19` (DLL visible, `dir_rc=0`) | pwsh.exe never started; AST parse + `-Status`/`-Stop` NOT RUN; no script executed |
| Delivery checks (local) | `bash scripts/delivery_check.sh --local` — `/var/tmp/opencode/tierb-wine/delivery-after-wine-docs.log` + Q2 independent rerun | `DELIVERY CHECK OK` (**84 checks**), exit **0** |
| JSON state valid | `python3 -m json.tool state/session-state.json` (orchestrator + Q2 rerun) | exit **0** |
| Panel — R1 correctness | lane verdict vs REPORT.md/logs 16/17/19 | **APPROVED** (cosmetic nit only) |
| Panel — R2 contract/holds | lane verdict (holds, secrets, append-only) | **APPROVED** |
| Panel — Q1 verbatim scope | lane verdict vs founder instruction + accept-BLOCKED choice | **APPROVED** |
| Panel — Q2 acceptance/evidence | lane verdict; reran delivery + JSON read-only | **APPROVED** |
| Scope holds | `git diff --name-only HEAD` (Q1/Q2) | exactly the 5 docs/state files; no code/ps1/CI/ADR/NORTH-STAR; no push; tag `v1.0.0` untouched; ADR-0007 proposed; logs local-only |

## Screenshots / artifacts
- **None new.** No UI change — screenshot gate **N/A**.
- Attempt artifacts (local-only): `/var/tmp/opencode/tierb-wine/REPORT.md`, logs `00`–`19`,
  `delivery-after-wine-docs.log`; pwsh 7.7.1 zip under `/var/tmp/opencode/tierb-wine/pwsh/`.
- Repo artifacts this burst: `docs/WINDOWS.md` BLOCKED notes, CHANGELOG bullet, state updates.

## Previous burst (closed 2026-12-26) — Tier B B1+B2+B4, merged locally @ `1b832a4`
`675c32b` (ps1 scripts + web cross-env/rimraf) + `e4bb456` (WINDOWS.md etc.) on
`feat/windows-tierb`, fast-forward merged to `main`, not pushed; panel all-approve after reruns;
`web_checks.sh` exit 0 + delivery 84 OK (logs `/var/tmp/opencode/tierb/`). Tier C strict NO-GO
(`b937b3b`, ADR-0007 proposed) stands.

## Next session signposts
- Branch/tip: **`main` @ `1b832a4` + this Wine-BLOCKED docs/state commit**; ahead of
  `origin/main` (was 7 at `1b832a4`), **not pushed**; `feat/windows-tierb@c767ee5` kept; tag
  `v1.0.0` untouched.
- State: `state/session-state.json` (appended: Wine BLOCKED decision + risk + next-action entry +
  artifact; `last_updated` 2026-12-26) · Handoff: `state/handoff/latest.md` · Context:
  `docs/activeContext.md` · `CHANGELOG.md` `[Unreleased]`.
- Evidence: `/var/tmp/opencode/tierb-wine/REPORT.md` + logs; `/var/tmp/opencode/tierb/` (B1+B2+B4
  gates); `docs/WINDOWS.md` checklist (NOT YET RUN).
- First action: **B3/B6 on a founder Windows host** per `docs/WINDOWS.md` (pin Windows zip sha256
  before B6). Holds unchanged: never commit `deploy/.env`/keys/datasets/models/local logs; no
  force-push; no tag operations; no push without approval; do not edit `docs/NORTH-STAR.md`
  (founder-only) or the P7 rendered block in `docs/EVALUATION.md`; no Windows-support claims until
  a real Windows-host run passes; no Wine-pwsh re-attempt without fresh approval + new evidence.
