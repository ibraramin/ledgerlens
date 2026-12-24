import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Trash2 } from "lucide-react";
import { useAuth } from "../../auth/AuthContext";
import { useApi } from "../../data/DataContext";
import { errorMessage } from "../../lib/api-error";
import type {
  LlmProviderSettings,
  LlmProviderSettingsInput,
  LlmProviderTestInput,
  LlmProviderTestResult,
} from "../../types";
import {
  Button,
  Card,
  CardContent,
  CardHeader,
  Checkbox,
  Field,
  Input,
  Select,
  Skeleton,
  Textarea,
} from "../../components/ui";

export interface LlmProviderCardProps {
  /** False for the offline demo snapshot (no live backend / no auth). */
  isDemo: boolean;
  /** Mirrors `/api/v1/system/info` → `auth.enabled`. */
  authEnabled: boolean;
}

interface FormErrors {
  baseUrl?: string;
  model?: string;
  apiKey?: string;
  extraHeaders?: string;
}

type ParsedHeaders =
  | { ok: true; value: Record<string, unknown> | undefined }
  | { ok: false };

function parseExtraHeaders(raw: string): ParsedHeaders {
  const trimmed = raw.trim();
  if (!trimmed) return { ok: true, value: undefined };
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      return { ok: false };
    }
    return { ok: true, value: parsed as Record<string, unknown> };
  } catch {
    return { ok: false };
  }
}

function sourceLabel(source: LlmProviderSettings["source"]): string {
  return source === "ui" ? "Saved in this app" : "Environment (deploy/.env)";
}

function apiKeyLabel(settings: LlmProviderSettings): string {
  if (!settings.api_key_set) return "Not set";
  return settings.api_key_hint ? `Set (${settings.api_key_hint})` : "Set";
}

const API_STYLES = [
  { value: "chat_completions", label: "Chat completions" },
  { value: "responses", label: "Responses API" },
];

/**
 * Admin-only LLM provider settings (BYOK): read back the effective source,
 * save an in-app endpoint/model/key override, test connectivity, or clear the
 * override. The stored key is never returned to the browser or refilled here.
 */
export function LlmProviderCard({ isDemo, authEnabled }: LlmProviderCardProps) {
  const api = useApi();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const available = !isDemo && authEnabled && user?.role === "admin";

  const settingsQuery = useQuery({
    queryKey: ["llm-provider"],
    queryFn: () => api.getLlmProviderSettings(),
    enabled: available,
  });
  const settings = settingsQuery.data;
  const encryptionConfigured = settings?.encryption_configured ?? false;

  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiStyle, setApiStyle] = useState("chat_completions");
  const [apiKey, setApiKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [extraHeaders, setExtraHeaders] = useState("");
  const [sessionId, setSessionId] = useState("");

  const [formErrors, setFormErrors] = useState<FormErrors>({});
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<LlmProviderTestResult | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const [confirmingClear, setConfirmingClear] = useState(false);
  const [clearError, setClearError] = useState<string | null>(null);

  useEffect(() => {
    if (!settings) return;
    setBaseUrl(settings.base_url);
    setModel(settings.model);
    setApiStyle(settings.api_style);
  }, [settings]);

  const saveMutation = useMutation({
    mutationFn: (body: LlmProviderSettingsInput) => api.updateLlmProviderSettings(body),
    onSuccess: (updated) => {
      setApiKey("");
      setClearKey(false);
      setExtraHeaders("");
      setSessionId("");
      setFormErrors({});
      setSaveError(null);
      setTestResult(null);
      setTestError(null);
      setSavedMessage("LLM provider settings saved.");
      queryClient.setQueryData(["llm-provider"], updated);
      void queryClient.invalidateQueries({ queryKey: ["llm-provider"] });
    },
    onError: (error) => {
      setSavedMessage(null);
      setSaveError(errorMessage(error));
    },
  });

  const testMutation = useMutation({
    mutationFn: (body: LlmProviderTestInput) => api.testLlmProviderSettings(body),
    onSuccess: (result) => {
      setTestError(null);
      setTestResult(result);
    },
    onError: (error) => {
      setTestResult(null);
      setTestError(errorMessage(error));
    },
  });

  const clearMutation = useMutation({
    mutationFn: () => api.deleteLlmProviderSettings(),
    onSuccess: () => {
      setConfirmingClear(false);
      setClearError(null);
      setApiKey("");
      setClearKey(false);
      setExtraHeaders("");
      setSessionId("");
      setFormErrors({});
      setSaveError(null);
      setTestResult(null);
      setTestError(null);
      setSavedMessage("Saved settings cleared. Using environment settings.");
      void queryClient.invalidateQueries({ queryKey: ["llm-provider"] });
    },
    onError: (error) => {
      setConfirmingClear(false);
      setClearError(errorMessage(error));
    },
  });

  if (!available) return null;

  function clearErrorFor(field: keyof FormErrors) {
    setFormErrors((previous) => {
      if (!previous[field]) return previous;
      const next = { ...previous };
      delete next[field];
      return next;
    });
  }

  function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSavedMessage(null);
    setSaveError(null);
    setTestResult(null);
    setTestError(null);

    const trimmedBase = baseUrl.trim();
    const trimmedModel = model.trim();
    const trimmedKey = apiKey.trim();
    const parsed = parseExtraHeaders(extraHeaders);
    const errors: FormErrors = {};
    if (!trimmedBase) errors.baseUrl = "Enter the base URL.";
    if (!trimmedModel) errors.model = "Enter a model.";
    if (trimmedKey && clearKey) {
      errors.apiKey = "Enter a new API key or tick “Clear saved key”, not both.";
    }
    if (!parsed.ok) errors.extraHeaders = "Enter a valid JSON object, or leave blank.";
    setFormErrors(errors);
    if (Object.keys(errors).length > 0 || !parsed.ok) return;

    const body: LlmProviderSettingsInput = {
      base_url: trimmedBase,
      model: trimmedModel,
      api_style: apiStyle,
      clear_api_key: clearKey,
    };
    if (trimmedKey && !clearKey) body.api_key = trimmedKey;
    if (parsed.value !== undefined) body.extra_headers = parsed.value;
    const trimmedSession = sessionId.trim();
    if (trimmedSession) body.session_id = trimmedSession;
    saveMutation.mutate(body);
  }

  function handleTest() {
    setSavedMessage(null);
    setTestResult(null);
    setTestError(null);
    const parsed = parseExtraHeaders(extraHeaders);
    if (!parsed.ok) {
      setFormErrors((previous) => ({
        ...previous,
        extraHeaders: "Enter a valid JSON object, or leave blank.",
      }));
      return;
    }
    clearErrorFor("extraHeaders");

    const body: LlmProviderTestInput = { api_style: apiStyle };
    const trimmedBase = baseUrl.trim();
    const trimmedModel = model.trim();
    const trimmedKey = apiKey.trim();
    const trimmedSession = sessionId.trim();
    if (trimmedBase) body.base_url = trimmedBase;
    if (trimmedModel) body.model = trimmedModel;
    if (clearKey) {
      body.api_key = "";
    } else if (trimmedKey) {
      body.api_key = trimmedKey;
    }
    if (parsed.value !== undefined) body.extra_headers = parsed.value;
    if (trimmedSession) body.session_id = trimmedSession;
    testMutation.mutate(body);
  }

  function handleClear() {
    setClearError(null);
    if (!confirmingClear) {
      setConfirmingClear(true);
      return;
    }
    clearMutation.mutate();
  }

  const busy = saveMutation.isPending || clearMutation.isPending || testMutation.isPending;

  return (
    <Card data-testid="llm-provider-card">
      <CardHeader
        title="LLM provider"
        description="Choose which LLM endpoint LedgerLens uses. Keys are stored encrypted on this server and are never shown again."
      />
      <CardContent className="space-y-5">
        {settingsQuery.isPending ? (
          <div role="status" aria-live="polite" className="space-y-2">
            <span className="sr-only">Loading LLM provider settings…</span>
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : settingsQuery.isError || !settings ? (
          <p role="alert" className="text-sm text-danger">
            {errorMessage(settingsQuery.error)}
          </p>
        ) : (
          <>
            <section aria-label="Current LLM provider" data-testid="llm-readback" className="space-y-3">
              <dl className="grid gap-x-6 gap-y-2 rounded-xl border border-border bg-raised/40 p-4 sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)]">
                <dt className="text-[0.8125rem] leading-6 text-muted">Source</dt>
                <dd className="text-sm leading-6 text-text" data-testid="llm-readback-source">
                  {sourceLabel(settings.source)}
                </dd>
                <dt className="text-[0.8125rem] leading-6 text-muted">Model</dt>
                <dd className="min-w-0 break-words font-mono text-[0.8125rem] leading-6 text-text">
                  {settings.model}
                </dd>
                <dt className="text-[0.8125rem] leading-6 text-muted">API style</dt>
                <dd className="font-mono text-[0.8125rem] leading-6 text-text">
                  {settings.api_style}
                </dd>
                <dt className="text-[0.8125rem] leading-6 text-muted">Endpoint host</dt>
                <dd className="min-w-0 break-words font-mono text-[0.8125rem] leading-6 text-text">
                  {settings.endpoint_host}
                </dd>
                <dt className="text-[0.8125rem] leading-6 text-muted">API key</dt>
                <dd className="text-sm leading-6 text-text" data-testid="llm-readback-key">
                  {apiKeyLabel(settings)}
                </dd>
              </dl>
              {!settings.encryption_configured ? (
                <div
                  role="note"
                  data-testid="llm-encryption-warning"
                  className="flex items-start gap-3 rounded-xl border border-warning/35 bg-warning-soft p-3.5 text-[0.8125rem] leading-5 text-warning-strong"
                >
                  <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                  <p>
                    App-stored keys are disabled on this server (set LL_SETTINGS_ENC_KEY). You can
                    still save endpoint/model; the key field will be rejected by the server.
                  </p>
                </div>
              ) : null}
            </section>

            <form onSubmit={handleSave} noValidate className="space-y-5">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field id="llm-base-url" label="Base URL" required error={formErrors.baseUrl}>
                  <Input
                    data-testid="llm-base-url"
                    type="text"
                    placeholder="https://api.example.com/v1"
                    value={baseUrl}
                    disabled={busy}
                    onChange={(event) => {
                      setBaseUrl(event.target.value);
                      clearErrorFor("baseUrl");
                      setSavedMessage(null);
                    }}
                  />
                </Field>
                <Field id="llm-model" label="Model" required error={formErrors.model}>
                  <Input
                    data-testid="llm-model"
                    type="text"
                    placeholder="gpt-4o-mini"
                    value={model}
                    disabled={busy}
                    onChange={(event) => {
                      setModel(event.target.value);
                      clearErrorFor("model");
                      setSavedMessage(null);
                    }}
                  />
                </Field>
                <Field id="llm-api-style" label="API style">
                  <Select
                    data-testid="llm-api-style"
                    value={apiStyle}
                    disabled={busy}
                    onChange={(event) => {
                      setApiStyle(event.target.value);
                      setSavedMessage(null);
                    }}
                  >
                    {API_STYLES.some((style) => style.value === apiStyle) ? null : (
                      <option value={apiStyle}>{apiStyle}</option>
                    )}
                    {API_STYLES.map((style) => (
                      <option key={style.value} value={style.value}>
                        {style.label}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field
                  id="llm-api-key"
                  label="API key"
                  hint={
                    encryptionConfigured
                      ? "Stored encrypted on this server. Leave blank to keep the saved key."
                      : "Leave blank to keep the saved key."
                  }
                  error={formErrors.apiKey}
                >
                  <Input
                    data-testid="llm-api-key"
                    type="password"
                    autoComplete="off"
                    placeholder={settings.api_key_hint ?? "sk-…"}
                    value={apiKey}
                    disabled={!encryptionConfigured || busy}
                    onChange={(event) => {
                      setApiKey(event.target.value);
                      clearErrorFor("apiKey");
                      setSavedMessage(null);
                    }}
                  />
                </Field>
              </div>

              <div>
                <Checkbox
                  id="llm-clear-key"
                  data-testid="llm-clear-key"
                  label="Clear saved key"
                  description="Remove the key saved in this app. The environment key (if any) is not affected."
                  checked={clearKey}
                  disabled={!settings.api_key_set || busy}
                  onChange={(event) => {
                    setClearKey(event.target.checked);
                    clearErrorFor("apiKey");
                    setSavedMessage(null);
                  }}
                />
              </div>

              <fieldset className="space-y-4 rounded-xl border border-border p-4">
                <legend className="px-1 text-xs font-semibold uppercase tracking-[0.12em] text-muted">
                  Advanced
                </legend>
                <Field
                  id="llm-extra-headers"
                  label="Extra headers (JSON)"
                  hint='Optional JSON object, for example {"X-Api-Version": "1"}.'
                  error={formErrors.extraHeaders}
                >
                  <Textarea
                    data-testid="llm-extra-headers"
                    placeholder="{}"
                    value={extraHeaders}
                    disabled={busy}
                    onChange={(event) => {
                      setExtraHeaders(event.target.value);
                      clearErrorFor("extraHeaders");
                      setSavedMessage(null);
                    }}
                  />
                </Field>
                <Field
                  id="llm-session-id"
                  label="Session ID"
                  hint="Optional, for gateways that expect a session header. Leave blank to keep the saved value."
                >
                  <Input
                    data-testid="llm-session-id"
                    type="text"
                    autoComplete="off"
                    value={sessionId}
                    disabled={busy}
                    onChange={(event) => {
                      setSessionId(event.target.value);
                      setSavedMessage(null);
                    }}
                  />
                </Field>
              </fieldset>

              <div className="flex flex-wrap items-center gap-3">
                <Button
                  type="submit"
                  variant="primary"
                  loading={saveMutation.isPending}
                  data-testid="llm-save"
                >
                  Save
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  loading={testMutation.isPending}
                  onClick={handleTest}
                  disabled={busy && !testMutation.isPending}
                  data-testid="llm-test"
                >
                  Test connection
                </Button>
                <span className="flex-1" />
                {confirmingClear ? (
                  <div className="flex flex-wrap items-center gap-2" data-testid="llm-clear-confirm-row">
                    <Button
                      type="button"
                      variant="danger"
                      loading={clearMutation.isPending}
                      leftIcon={<Trash2 />}
                      onClick={handleClear}
                      data-testid="llm-clear-confirm"
                    >
                      Confirm clear
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => setConfirmingClear(false)}
                      disabled={clearMutation.isPending}
                      data-testid="llm-clear-cancel"
                    >
                      Cancel
                    </Button>
                  </div>
                ) : (
                  <Button
                    type="button"
                    variant="ghost"
                    leftIcon={<Trash2 />}
                    onClick={handleClear}
                    disabled={busy}
                    data-testid="llm-clear-settings"
                  >
                    Clear saved settings
                  </Button>
                )}
              </div>
            </form>

            {savedMessage ? (
              <p
                role="status"
                aria-live="polite"
                data-testid="llm-saved-status"
                className="flex items-start gap-2 text-sm font-medium text-success-strong"
              >
                <CheckCircle2 aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{savedMessage}</span>
              </p>
            ) : null}

            {saveError ? (
              <p role="alert" data-testid="llm-save-error" className="text-sm text-danger">
                {saveError}
              </p>
            ) : null}

            {clearError ? (
              <p role="alert" data-testid="llm-clear-error" className="text-sm text-danger">
                {clearError}
              </p>
            ) : null}

            {testResult ? (
              <p
                role="status"
                aria-live="polite"
                data-testid="llm-test-result"
                className={
                  testResult.ok
                    ? "text-sm font-medium text-success-strong"
                    : "text-sm font-medium text-danger"
                }
              >
                {testResult.ok
                  ? `Connection OK (${testResult.latency_ms} ms).`
                  : `Connection failed: ${testResult.error ?? "unknown error"} (${testResult.latency_ms} ms).`}
              </p>
            ) : null}

            {testError ? (
              <p role="alert" data-testid="llm-test-error" className="text-sm text-danger">
                {testError}
              </p>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}
