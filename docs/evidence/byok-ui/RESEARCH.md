# BYOK LLM provider UI — Research Note

**Scope:** in-app LLM endpoint/key entry on the Settings page (web UI only).
**Reviewed:** `SettingsPage.tsx`, `settings/TokensCard.tsx`, `settings/helpers.ts`, `docs/evidence/p5/RESEARCH.md`.

## Viewers and the question each brings to Settings

| Viewer | Question | What the card must answer first |
|---|---|---|
| Workspace admin / operator | "Where does the LLM come from now, and can I override it without `.env`?" | Current source (app vs environment), model, endpoint host, whether a key is set — then the form. |
| Regular user (non-admin) | "Can I change model/key settings?" | Nothing: hidden for `role !== admin`, matching the admin-only API. |
| Demo visitor | "Is this a real backend setting?" | Nothing: hidden in demo mode (snapshot has no admin API/store). |

## Chosen format

- **One card mirroring the API tokens card** (`TokensCard.tsx`): header, readback panel, form, actions,
  inline status/error copy.
- **Readback answers "what is in effect?" before editing:** labelled rows for Source ("Saved in this
  app" / "Environment (deploy/.env)"), Model, API style, Endpoint host, API key ("Set (••••1234)"
  from hint / "Not set"). The key itself is never displayed.
- **Key input is a password field, never refilled:** always starts blank; placeholder is the hint or
  `sk-…`; helper says "Leave blank to keep the saved key". A "Clear saved key" checkbox (enabled
  only when a key is set) is mutually exclusive with a typed key — both together is an inline error
  before submit. This mirrors the backend contract (blank = keep, clear = remove).
- **Plain language for encryption:** say "stored encrypted on this server"; never name the cipher or
  singleton. If encryption is unconfigured, show the actionable warning naming
  `LL_SETTINGS_ENC_KEY` and disable only the key input — endpoint/model still save.
- **Feedback in place:** field errors via `Field` (`aria-invalid`/`aria-describedby`); API envelope
  errors in-card with `role="alert"` (no `alert()`); success/test results in `role="status"` regions.
  Clear-settings is a two-step inline confirm ("Clear saved settings" → "Confirm clear") because
  TokensCard has no modal pattern.
- **Connection test reads the form, not saved state:** sends non-empty form values; blank key is
  omitted so the server uses the saved/env key; result is a plain OK/failure line with latency.

## Density

- One card. Primary actions: Save + Test connection. Destructive clear sits apart at the right.
  Primary fields: Base URL, Model, API style, API key. Optional Extra headers JSON and Session ID
  are grouped in an "Advanced" fieldset so routine edits stay short.
- Labels sentence case; rows match SettingsPage's muted-label/value scale. No new visual language.
