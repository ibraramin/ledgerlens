import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiProvider, type LedgerApi } from "../../data/DataContext";
import type {
  LlmProviderSettings,
  LlmProviderTestResult,
} from "../../types";
import { LlmProviderCard } from "./LlmProviderCard";

const authState = vi.hoisted(() => ({ role: "admin" as string | null }));

vi.mock("../../auth/AuthContext", () => ({
  useAuth: () => ({
    user:
      authState.role === null
        ? null
        : {
            email: "admin@example.com",
            name: "Admin",
            role: authState.role,
            isStub: false,
          },
    token: "token",
    isAuthenticated: true,
    isStub: false,
    login: async () => undefined,
    logout: () => undefined,
  }),
}));

function makeSettings(overrides: Partial<LlmProviderSettings> = {}): LlmProviderSettings {
  return {
    source: "env",
    base_url: "http://127.0.0.1:8081/v1",
    model: "qwen3-4b-instruct-2507",
    api_style: "chat_completions",
    endpoint_host: "127.0.0.1",
    api_key_set: false,
    api_key_hint: null,
    extra_headers_keys: [],
    session_id_set: false,
    encryption_configured: true,
    ...overrides,
  };
}

interface SetupOptions {
  isDemo?: boolean;
  authEnabled?: boolean;
  role?: string | null;
  settings?: LlmProviderSettings;
}

function setup(apiOverrides: Partial<LedgerApi> = {}, options: SetupOptions = {}) {
  const settings = options.settings ?? makeSettings();
  const getLlmProviderSettings = vi.fn().mockResolvedValue(settings);
  const updateLlmProviderSettings = vi.fn().mockResolvedValue(
    makeSettings({ source: "ui", api_key_set: true, api_key_hint: "••••1234" }),
  );
  const deleteLlmProviderSettings = vi.fn().mockResolvedValue(undefined);
  const testLlmProviderSettings = vi.fn().mockResolvedValue({
    ok: true,
    error: null,
    latency_ms: 42,
  } satisfies LlmProviderTestResult);
  const api = {
    getLlmProviderSettings,
    updateLlmProviderSettings,
    deleteLlmProviderSettings,
    testLlmProviderSettings,
    ...apiOverrides,
  } as unknown as LedgerApi;
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return {
    api,
    getLlmProviderSettings,
    updateLlmProviderSettings,
    deleteLlmProviderSettings,
    testLlmProviderSettings,
    render: (renderOptions: SetupOptions = {}) => {
      authState.role =
        renderOptions.role === undefined
          ? options.role === undefined
            ? "admin"
            : options.role
          : renderOptions.role;
      const isDemo = renderOptions.isDemo ?? options.isDemo ?? false;
      const authEnabled = renderOptions.authEnabled ?? options.authEnabled ?? true;
      return render(
        <QueryClientProvider client={qc}>
          <ApiProvider api={api}>
            <LlmProviderCard isDemo={isDemo} authEnabled={authEnabled} />
          </ApiProvider>
        </QueryClientProvider>,
      );
    },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  authState.role = "admin";
});

describe("LlmProviderCard", () => {
  it("shows the readback and form for an admin when the effective source is env", async () => {
    const { render: renderCard, getLlmProviderSettings } = setup();
    renderCard();
    expect(await screen.findByTestId("llm-provider-card")).toBeInTheDocument();
    expect(await screen.findByTestId("llm-readback-source")).toHaveTextContent(
      "Environment (deploy/.env)",
    );
    expect(screen.getByTestId("llm-readback-key")).toHaveTextContent("Not set");
    expect(screen.getByTestId("llm-base-url")).toHaveValue("http://127.0.0.1:8081/v1");
    expect(screen.getByTestId("llm-model")).toHaveValue("qwen3-4b-instruct-2507");
    expect(screen.getByTestId("llm-api-style")).toHaveValue("chat_completions");
    const keyInput = screen.getByTestId("llm-api-key");
    expect(keyInput).toHaveAttribute("type", "password");
    expect(keyInput).toHaveValue("");
    expect(getLlmProviderSettings).toHaveBeenCalledTimes(1);
  });

  it("hides the card from non-admin users without calling the API", async () => {
    const { render: renderCard, getLlmProviderSettings } = setup({}, { role: "user" });
    renderCard();
    expect(screen.queryByTestId("llm-provider-card")).not.toBeInTheDocument();
    expect(getLlmProviderSettings).not.toHaveBeenCalled();
  });

  it("hides the card in demo mode without calling the API", async () => {
    const { render: renderCard, getLlmProviderSettings } = setup({}, { isDemo: true });
    renderCard();
    expect(screen.queryByTestId("llm-provider-card")).not.toBeInTheDocument();
    expect(getLlmProviderSettings).not.toHaveBeenCalled();
  });

  it("saves the entered key, then clears the password field and shows confirmation", async () => {
    const user = userEvent.setup();
    const { render: renderCard, updateLlmProviderSettings } = setup();
    renderCard();
    const keyInput = await screen.findByTestId("llm-api-key");
    await user.type(keyInput, "sk-live-123");
    await user.click(screen.getByTestId("llm-save"));

    await waitFor(() => expect(updateLlmProviderSettings).toHaveBeenCalledTimes(1));
    expect(updateLlmProviderSettings).toHaveBeenCalledWith(
      expect.objectContaining({
        base_url: "http://127.0.0.1:8081/v1",
        model: "qwen3-4b-instruct-2507",
        api_style: "chat_completions",
        api_key: "sk-live-123",
        clear_api_key: false,
      }),
    );
    await waitFor(() => expect(screen.getByTestId("llm-api-key")).toHaveValue(""));
    expect(await screen.findByTestId("llm-saved-status")).toHaveTextContent(/saved/i);
  });

  it("omits api_key from the save payload when the key field is blank", async () => {
    const user = userEvent.setup();
    const { render: renderCard, updateLlmProviderSettings } = setup();
    renderCard();
    await screen.findByTestId("llm-save");
    await user.click(screen.getByTestId("llm-save"));

    await waitFor(() => expect(updateLlmProviderSettings).toHaveBeenCalledTimes(1));
    const payload = updateLlmProviderSettings.mock.calls[0][0];
    expect(payload).not.toHaveProperty("api_key");
    expect(payload).not.toHaveProperty("extra_headers");
  });

  it("rejects a new key combined with Clear saved key before submitting", async () => {
    const user = userEvent.setup();
    const { render: renderCard, updateLlmProviderSettings } = setup(
      {},
      { settings: makeSettings({ api_key_set: true, api_key_hint: "••••1234" }) },
    );
    renderCard();
    const keyInput = await screen.findByTestId("llm-api-key");
    await user.type(keyInput, "sk-new-key");
    await user.click(screen.getByTestId("llm-clear-key"));
    await user.click(screen.getByTestId("llm-save"));

    expect(
      await screen.findByText(/Enter a new API key or tick .* not both/i),
    ).toBeInTheDocument();
    expect(updateLlmProviderSettings).not.toHaveBeenCalled();
  });

  it("shows an inline error and does not submit for invalid extra-headers JSON", async () => {
    const user = userEvent.setup();
    const { render: renderCard, updateLlmProviderSettings } = setup();
    renderCard();
    const textarea = await screen.findByTestId("llm-extra-headers");
    await user.type(textarea, "{{bad json");
    await user.click(screen.getByTestId("llm-save"));

    expect(await screen.findByText(/Enter a valid JSON object/i)).toBeInTheDocument();
    expect(updateLlmProviderSettings).not.toHaveBeenCalled();
  });

  it("tests the current form values and reports an OK result", async () => {
    const user = userEvent.setup();
    const { render: renderCard, testLlmProviderSettings } = setup();
    renderCard();
    await screen.findByTestId("llm-test");
    await user.click(screen.getByTestId("llm-test"));

    await waitFor(() => expect(testLlmProviderSettings).toHaveBeenCalledTimes(1));
    const payload = testLlmProviderSettings.mock.calls[0][0];
    expect(payload).not.toHaveProperty("api_key");
    expect(payload).toMatchObject({
      base_url: "http://127.0.0.1:8081/v1",
      model: "qwen3-4b-instruct-2507",
      api_style: "chat_completions",
    });
    expect(await screen.findByTestId("llm-test-result")).toHaveTextContent(
      "Connection OK (42 ms).",
    );
  });

  it("sends an empty api_key override when testing with Clear saved key ticked", async () => {
    const user = userEvent.setup();
    const { render: renderCard, testLlmProviderSettings } = setup(
      {},
      { settings: makeSettings({ source: "ui", api_key_set: true, api_key_hint: "••••1234" }) },
    );
    renderCard();
    await screen.findByTestId("llm-test");
    await user.click(screen.getByTestId("llm-clear-key"));
    await user.click(screen.getByTestId("llm-test"));

    await waitFor(() => expect(testLlmProviderSettings).toHaveBeenCalledTimes(1));
    const payload = testLlmProviderSettings.mock.calls[0][0];
    expect(payload).toMatchObject({ api_key: "" });
  });

  it("clears saved settings only after inline confirmation", async () => {
    const user = userEvent.setup();
    const { render: renderCard, deleteLlmProviderSettings } = setup();
    renderCard();
    await screen.findByTestId("llm-clear-settings");
    await user.click(screen.getByTestId("llm-clear-settings"));
    expect(deleteLlmProviderSettings).not.toHaveBeenCalled();
    expect(screen.getByTestId("llm-clear-confirm")).toBeInTheDocument();

    await user.click(screen.getByTestId("llm-clear-confirm"));
    await waitFor(() => expect(deleteLlmProviderSettings).toHaveBeenCalledTimes(1));
    expect(await screen.findByTestId("llm-saved-status")).toHaveTextContent(/cleared/i);
  });

  it("shows the encryption warning and disables the key input when encryption is not configured", async () => {
    const { render: renderCard } = setup(
      {},
      { settings: makeSettings({ encryption_configured: false }) },
    );
    renderCard();
    const warning = await screen.findByTestId("llm-encryption-warning");
    expect(warning).toHaveTextContent("LL_SETTINGS_ENC_KEY");
    expect(warning).toHaveTextContent(/App-stored keys are disabled on this server/i);
    expect(screen.getByTestId("llm-api-key")).toBeDisabled();
  });
});
