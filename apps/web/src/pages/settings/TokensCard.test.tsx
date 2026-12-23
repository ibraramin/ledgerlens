import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { LedgerApi } from "../../data/DataContext";
import { ApiProvider } from "../../data/DataContext";
import type { TokenCreatedOut, TokenOut } from "../../types";
import { TokensCard } from "./TokensCard";

const now = "2026-12-23T10:00:00Z";

function makeToken(overrides: Partial<TokenOut> = {}): TokenOut {
  return {
    id: "tok-1",
    name: "CI import",
    prefix: "ll_ab12cd34",
    scopes: ["read", "write"],
    created_at: now,
    last_used_at: null,
    expires_at: null,
    revoked_at: null,
    ...overrides,
  };
}

function setup(apiOverrides: Partial<LedgerApi> = {}) {
  const listTokens = vi.fn().mockResolvedValue({ tokens: [makeToken()] });
  const createToken = vi.fn().mockResolvedValue({
    ...makeToken({ id: "tok-2", name: "Script", prefix: "ll_deadbeef" }),
    token: "ll_deadbeef_plaintext-shown-once",
  } satisfies TokenCreatedOut);
  const revokeToken = vi.fn().mockResolvedValue(undefined);
  const api = {
    listTokens,
    createToken,
    revokeToken,
    ...apiOverrides,
  } as unknown as LedgerApi;
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return {
    api,
    listTokens,
    createToken,
    revokeToken,
    render: (isDemo = false, authEnabled = true) =>
      render(
        <QueryClientProvider client={qc}>
          <ApiProvider api={api}>
            <TokensCard isDemo={isDemo} authEnabled={authEnabled} />
          </ApiProvider>
        </QueryClientProvider>,
      ),
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("TokensCard", () => {
  it("lists tokens with prefix and status, and revokes an active token", async () => {
    const user = userEvent.setup();
    const { render: renderCard, revokeToken, listTokens } = setup({
      listTokens: vi
        .fn()
        .mockResolvedValueOnce({
          tokens: [
            makeToken(),
            makeToken({ id: "tok-old", name: "Old token", revoked_at: now }),
          ],
        })
        .mockResolvedValue({
          tokens: [
            makeToken({ id: "tok-1", revoked_at: now }),
            makeToken({ id: "tok-old", name: "Old token", revoked_at: now }),
          ],
        }),
    });
    renderCard();
    const rows = await screen.findAllByTestId("token-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("CI import")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Active")).toBeInTheDocument();
    expect(within(rows[0]).getByText(/ll_ab12cd34/)).toBeInTheDocument();
    expect(within(rows[1]).getByText("Revoked")).toBeInTheDocument();
    expect(within(rows[1]).queryByTestId("token-revoke")).not.toBeInTheDocument();

    const listTokensMock = vi.mocked(listTokens);
    void listTokensMock;
    await user.click(within(rows[0]).getByTestId("token-revoke"));
    expect(revokeToken).toHaveBeenCalledWith("tok-1");
    await waitFor(() => {
      const updated = screen.getAllByTestId("token-row");
      expect(within(updated[0]).getByText("Revoked")).toBeInTheDocument();
    });
  });

  it("creates a token, shows the plaintext exactly once, and validates blank names", async () => {
    const user = userEvent.setup();
    const { render: renderCard, createToken } = setup();
    renderCard();
    await screen.findByTestId("token-row");

    await user.click(screen.getByTestId("token-create"));
    expect(screen.getByText("Enter a name for the token.")).toBeInTheDocument();
    expect(createToken).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText("Token name"), "Script");
    await user.click(screen.getByTestId("token-create"));
    expect(createToken).toHaveBeenCalledWith({ name: "Script", scopes: ["read", "write"] });
    const created = await screen.findByTestId("token-created");
    expect(within(created).getByTestId("token-created-value")).toHaveTextContent(
      "ll_deadbeef_plaintext-shown-once",
    );
    expect(within(created).getByText(/will not be shown again/i)).toBeInTheDocument();
    await user.click(screen.getByTestId("token-created-dismiss"));
    expect(screen.queryByTestId("token-created")).not.toBeInTheDocument();
    expect(screen.queryByText("ll_deadbeef_plaintext-shown-once")).not.toBeInTheDocument();
  });

  it("shows the unavailable note in demo mode or when auth is disabled", async () => {
    const first = setup();
    const { unmount } = first.render(true, true);
    expect(await screen.findByTestId("tokens-placeholder")).toBeInTheDocument();
    expect(first.listTokens).not.toHaveBeenCalled();
    unmount();
    const second = setup();
    second.render(false, false);
    expect(await screen.findByTestId("tokens-placeholder")).toBeInTheDocument();
    expect(second.listTokens).not.toHaveBeenCalled();
  });
});
