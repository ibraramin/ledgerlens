import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { ToastProvider } from "../ui/Toast";
import { ApiProvider, useApi, type LedgerApi } from "../../data/DataContext";
import type { SystemInfo } from "../../types";
import { DemoBanner } from "./DemoBanner";

vi.mock("../../data/mode", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../data/mode")>();
  return { ...actual, IS_DEMO: true };
});

function Probe() {
  const api = useApi();
  const query = useQuery({
    queryKey: ["probe"],
    queryFn: () => api.getSystemInfo(),
  });
  return <div data-testid="probe">{query.data?.version ?? "loading"}</div>;
}

describe("DemoBanner", () => {
  it("resets the demo store, refetches active queries, stales inactive ones and dispatches the reset event", async () => {
    let version = "v1";
    const resetDemo = vi.fn(async () => {
      version = "v2";
    });
    const getSystemInfo = vi.fn(async () => ({ version }) as unknown as SystemInfo);
    const api = { resetDemo, getSystemInfo } as unknown as LedgerApi;

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    queryClient.setQueryData(["inactive-probe"], "from-previous-snapshot");

    const onReset = vi.fn();
    window.addEventListener("ledgerlens:demo-reset", onReset);

    try {
      const user = userEvent.setup();
      render(
        <QueryClientProvider client={queryClient}>
          <ToastProvider>
            <ApiProvider api={api}>
              <DemoBanner />
              <Probe />
            </ApiProvider>
          </ToastProvider>
        </QueryClientProvider>,
      );

      expect(await screen.findByText("v1")).toBeInTheDocument();
      expect(getSystemInfo).toHaveBeenCalledTimes(1);

      await user.click(screen.getByRole("button", { name: "Reset demo data" }));
      const dialog = await screen.findByRole("dialog", { name: "Reset demo data?" });
      await user.click(within(dialog).getByRole("button", { name: "Reset demo data" }));

      await waitFor(() => expect(resetDemo).toHaveBeenCalledTimes(1));
      // Active observer refetches and sees the pristine snapshot.
      await waitFor(() => expect(screen.getByTestId("probe")).toHaveTextContent("v2"));
      expect(getSystemInfo).toHaveBeenCalledTimes(2);
      // Inactive cached queries are marked stale so their next mount refetches.
      const inactive = queryClient.getQueryCache().find({ queryKey: ["inactive-probe"] });
      expect(inactive?.isStale()).toBe(true);
      expect(onReset).toHaveBeenCalledTimes(1);
      expect(await screen.findByText("Demo data reset")).toBeInTheDocument();
    } finally {
      window.removeEventListener("ledgerlens:demo-reset", onReset);
    }
  });
});
