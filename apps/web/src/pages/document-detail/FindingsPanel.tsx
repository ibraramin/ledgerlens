import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import {
  Badge,
  Button,
  Dialog,
  EmptyState,
  Field,
  SeverityBadge,
  Textarea,
  useToast,
  type BadgeTone,
} from "../../components/ui";
import { useApi } from "../../data/DataContext";
import { errorMessage } from "../../lib/api-error";
import { fieldLabel, ruleLabel } from "../../lib/domain";
import { fmtDateTime } from "../../lib/format";
import type { Finding } from "../../types";
import { findingStatusLabel, sortFindings } from "./helpers";

const NOTE_ID = "detail-finding-note";
const NOTE_MAX_LENGTH = 500;

type ResolveAction = "resolve" | "ignore";

interface DialogState {
  finding: Finding;
  action: ResolveAction;
}

const ACTION_COPY: Record<ResolveAction, { title: string; description: string; submit: string; success: string; placeholder: string }> = {
  resolve: {
    title: "Resolve finding",
    description:
      "Resolve when the corrected value no longer triggers this rule; validation re-runs and the finding is marked resolved.",
    submit: "Resolve finding",
    success: "Finding resolved",
    placeholder: "What did you correct, and where?",
  },
  ignore: {
    title: "Ignore finding",
    description:
      "Ignore accepts the finding with a recorded reason; it stays in history and no longer blocks approval.",
    submit: "Ignore finding",
    success: "Finding ignored",
    placeholder: "Why is this finding acceptable?",
  },
};

function statusTone(status: string): BadgeTone {
  switch (status.toLowerCase()) {
    case "resolved":
      return "success";
    case "ignored":
      return "neutral";
    default:
      return "warning";
  }
}

export interface FindingsPanelProps {
  documentId: string;
  findings: Finding[];
}

/**
 * Findings for the selected record: sorted by severity, with Resolve/Ignore
 * each requiring a recorded note (backend requires a non-empty note).
 */
export function FindingsPanel({ documentId, findings }: FindingsPanelProps) {
  const api = useApi();
  const qc = useQueryClient();
  const { toast } = useToast();

  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [note, setNote] = useState("");
  const [noteError, setNoteError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const sorted = sortFindings(findings);

  function openDialog(finding: Finding, action: ResolveAction) {
    setDialog({ finding, action });
    setNote("");
    setNoteError(null);
  }

  function closeDialog() {
    if (submitting) return;
    setDialog(null);
    setNote("");
    setNoteError(null);
  }

  async function handleSubmit() {
    if (!dialog || submitting) return;
    const trimmed = note.trim();
    if (!trimmed) {
      setNoteError("Add a note explaining this decision.");
      textareaRef.current?.focus();
      return;
    }

    const { finding, action } = dialog;
    setSubmitting(true);
    try {
      await api.resolveFinding(documentId, finding.id, { action, note: trimmed });
      toast({
        title: ACTION_COPY[action].success,
        description:
          action === "resolve"
            ? "Validation re-ran and the finding is marked resolved."
            : "The finding stays in history and no longer blocks approval.",
        tone: "success",
      });
      setDialog(null);
      setNote("");
      setNoteError(null);
      void qc.invalidateQueries({ queryKey: ["document", documentId] });
      void qc.invalidateQueries({ queryKey: ["document-history", documentId] });
      void qc.invalidateQueries({ queryKey: ["documents"] });
      void qc.invalidateQueries({ queryKey: ["stats"] });
    } catch (error) {
      // Keep the dialog open with the note preserved so the analyst can retry.
      toast({
        title: "Couldn't save the finding",
        description: errorMessage(error),
        tone: "error",
      });
    } finally {
      setSubmitting(false);
    }
  }

  const copy = dialog ? ACTION_COPY[dialog.action] : ACTION_COPY.resolve;

  return (
    <div data-testid="findings-panel" className="space-y-3">
      {sorted.length === 0 ? (
        <EmptyState title="No findings" description="All validation checks passed for this record." />
      ) : (
        <>
          <p
            data-testid="findings-context"
            className="rounded-lg border border-border bg-raised/50 px-3 py-2 text-xs leading-5 text-muted"
          >
            <span className="font-medium text-text">Validation checks on the extracted data</span>
            {" — "}extraction succeeded, so an open finding is not a processing error. Severity
            (Error, Warning, Info) describes the mismatch; any open finding marked{" "}
            <span className="font-medium text-text">Needs confirmation to approve</span> holds
            approval until you resolve or ignore it (a Warning can too).
          </p>
          <ul className="space-y-3">
          {sorted.map((finding) => {
            const status = (finding.status ?? "open").toLowerCase();
            const isOpen = status === "open";
            return (
              <li
                key={finding.id}
                data-testid="finding-row"
                data-finding-id={String(finding.id)}
                data-rule-code={finding.rule_code}
                className="rounded-xl border border-border bg-surface p-4"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <SeverityBadge severity={finding.severity} />
                  <h3 className="text-sm font-semibold leading-6 text-text">
                    {ruleLabel(finding.rule_code)}
                  </h3>
                  <Badge tone={statusTone(status)}>{findingStatusLabel(status)}</Badge>
                  {finding.blocks_auto_approval && isOpen ? (
                    <span className="text-xs text-muted">Needs confirmation to approve</span>
                  ) : null}
                  {finding.field ? (
                    <span className="ml-auto text-xs text-muted">
                      Field: <span className="font-medium text-text">{fieldLabel(finding.field)}</span>
                    </span>
                  ) : null}
                </div>

                <p className="mt-2 text-sm leading-6 text-text">{finding.message}</p>

                {finding.expected !== null || finding.actual !== null ? (
                  <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs leading-5">
                    {finding.expected !== null ? (
                      <>
                        <dt className="text-muted">Expected</dt>
                        <dd className="break-words font-mono text-text">{finding.expected}</dd>
                      </>
                    ) : null}
                    {finding.actual !== null ? (
                      <>
                        <dt className="text-muted">Actual</dt>
                        <dd className="break-words font-mono text-text">{finding.actual}</dd>
                      </>
                    ) : null}
                  </dl>
                ) : null}

                {!isOpen ? (
                  <div className="mt-3 rounded-lg border border-border bg-raised/50 px-3 py-2 text-xs leading-5 text-muted">
                    {finding.resolution_note ? (
                      <p className="text-text">
                        <span className="font-medium">Note:</span> {finding.resolution_note}
                      </p>
                    ) : null}
                    <p className="mt-0.5">
                      {findingStatusLabel(status)}
                      {finding.resolved_by ? ` by ${finding.resolved_by}` : ""}
                      {finding.resolved_at ? ` · ${fmtDateTime(finding.resolved_at)}` : ""}
                    </p>
                  </div>
                ) : (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      data-testid={`resolve-finding-${finding.id}`}
                      onClick={() => openDialog(finding, "resolve")}
                      leftIcon={<Check />}
                    >
                      Resolve finding
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      data-testid={`ignore-finding-${finding.id}`}
                      onClick={() => openDialog(finding, "ignore")}
                    >
                      Ignore finding
                    </Button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
        </>
      )}

      <Dialog
        open={dialog !== null}
        onClose={closeDialog}
        title={copy.title}
        description={copy.description}
        size="md"
        initialFocusRef={textareaRef}
        footer={
          <>
            <Button variant="secondary" onClick={closeDialog} disabled={submitting}>
              Cancel
            </Button>
            <Button
              onClick={() => void handleSubmit()}
              loading={submitting}
              loadingLabel="Saving…"
              data-testid="finding-submit"
            >
              {copy.submit}
            </Button>
          </>
        }
      >
        {dialog ? (
          <div className="space-y-3">
            <div className="rounded-lg border border-border bg-raised/60 px-3 py-2">
              <p className="text-sm font-medium leading-6 text-text">
                {ruleLabel(dialog.finding.rule_code)}
              </p>
              <p className="mt-0.5 text-[0.8125rem] leading-5 text-muted">{dialog.finding.message}</p>
            </div>
            <Field
              id={NOTE_ID}
              label="Resolution note"
              hint="Required. Recorded in the audit history."
              error={noteError ?? undefined}
              required
            >
              <Textarea
                ref={textareaRef}
                data-testid="finding-note"
                value={note}
                rows={3}
                maxLength={NOTE_MAX_LENGTH}
                disabled={submitting}
                placeholder={copy.placeholder}
                onChange={(event) => {
                  setNote(event.target.value);
                  if (noteError) setNoteError(null);
                }}
              />
            </Field>
          </div>
        ) : null}
      </Dialog>
    </div>
  );
}

export default FindingsPanel;
