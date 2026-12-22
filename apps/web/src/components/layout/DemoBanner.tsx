import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { FlaskConical, RotateCcw } from "lucide-react";
import { IS_DEMO } from "../../data/mode";
import { useApi } from "../../data/DataContext";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { useToast } from "../ui/Toast";

/**
 * Persistent neutral demo notice, shown above the page title on every route
 * when IS_DEMO is true (RESEARCH.md §4 "Demo mode"): info tone, no dismiss,
 * DEMO tag, and a confirmed "Reset demo data" action.
 */
export function DemoBanner() {
  const api = useApi();
  const qc = useQueryClient();
  const { toast } = useToast();
  const [open, setOpen] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!IS_DEMO) return null;

  const openDialog = () => {
    setError(null);
    setOpen(true);
  };

  const closeDialog = () => {
    if (resetting) return; // keep the dialog open while a reset is in flight
    setOpen(false);
    setError(null);
  };

  const handleReset = async () => {
    setResetting(true);
    setError(null);
    try {
      await api.resetDemo();
      // Refetch every mounted query from the pristine snapshot; inactive
      // queries are marked stale and refresh when next mounted.
      await qc.invalidateQueries();
      // Let pages drop local state derived from the previous snapshot.
      window.dispatchEvent(new Event("ledgerlens:demo-reset"));
      setOpen(false);
      toast({
        title: "Demo data reset",
        description: "The sample snapshot is back to its original state.",
        tone: "success",
      });
    } catch (err) {
      console.error("Reset demo data failed", err);
      setError(
        "Couldn't reset the demo data — the local snapshot didn't respond. Your changes are still here. Try again.",
      );
    } finally {
      setResetting(false);
    }
  };

  return (
    <div
      role="note"
      aria-label="Demo mode"
      className="mb-6 flex flex-wrap items-center gap-x-3 gap-y-2.5 rounded-xl border border-info/30 bg-info-soft px-4 py-3 text-sm text-info-strong"
    >
      <FlaskConical aria-hidden="true" className="h-[18px] w-[18px] shrink-0" />
      <p className="min-w-0 flex-1 basis-64 leading-6">
        <span className="mr-2 inline-flex items-center rounded border border-current/40 px-1.5 py-px align-[1px] text-[0.625rem] font-bold uppercase tracking-[0.14em]">
          DEMO
        </span>
        Demo data — no live invoices are processed. Changes are stored only in this browser.
      </p>
      <Button
        variant="secondary"
        size="sm"
        leftIcon={<RotateCcw />}
        onClick={openDialog}
        className="shrink-0"
      >
        Reset demo data
      </Button>

      <ConfirmDialog
        open={open}
        onClose={closeDialog}
        onConfirm={handleReset}
        title="Reset demo data?"
        description="This removes the changes you've made in this browser and restores the original sample snapshot. This can't be undone."
        confirmLabel="Reset demo data"
        cancelLabel="Keep my changes"
        loadingLabel="Resetting…"
        tone="danger"
        loading={resetting}
      >
        {error ? (
          <p
            role="alert"
            className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-[0.8125rem] leading-5 text-danger-strong"
          >
            {error}
          </p>
        ) : null}
      </ConfirmDialog>
    </div>
  );
}
