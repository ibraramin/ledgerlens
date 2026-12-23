import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plus, ShieldAlert, Trash2 } from "lucide-react";
import { useApi } from "../../data/DataContext";
import { errorMessage } from "../../lib/api-error";
import type { TokenCreatedOut, TokenOut } from "../../types";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  EmptyState,
  Input,
  Skeleton,
} from "../../components/ui";

function tokenStatus(token: TokenOut): { label: string; tone: "neutral" | "success" | "danger" } {
  if (token.revoked_at) return { label: "Revoked", tone: "neutral" };
  if (token.expires_at && new Date(token.expires_at).getTime() <= Date.now()) {
    return { label: "Expired", tone: "danger" };
  }
  return { label: "Active", tone: "success" };
}

function fmtWhen(iso: string | null): string {
  if (!iso) return "Never";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export interface TokensCardProps {
  /** False for the offline demo snapshot (no live backend / no auth). */
  isDemo: boolean;
  /** Mirrors `/api/v1/system/info` → `auth.enabled`. */
  authEnabled: boolean;
}

/**
 * API token management (Plan 6): create (plaintext shown exactly once), list
 * metadata, revoke. Demo mode never shows live token controls.
 */
export function TokensCard({ isDemo, authEnabled }: TokensCardProps) {
  const api = useApi();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [created, setCreated] = useState<TokenCreatedOut | null>(null);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [revokeError, setRevokeError] = useState<string | null>(null);

  const available = !isDemo && authEnabled;
  const tokensQuery = useQuery({
    queryKey: ["api-tokens"],
    queryFn: () => api.listTokens(),
    enabled: available,
  });
  const tokens = tokensQuery.data?.tokens ?? [];

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setCreateError("Enter a name for the token.");
      return;
    }
    setCreating(true);
    setCreateError(null);
    try {
      const token = await api.createToken({ name: trimmed, scopes: ["read", "write"] });
      setCreated(token);
      setName("");
      await queryClient.invalidateQueries({ queryKey: ["api-tokens"] });
    } catch (error) {
      setCreateError(errorMessage(error));
    } finally {
      setCreating(false);
    }
  }

  async function handleRevoke(token: TokenOut) {
    setRevokingId(token.id);
    setRevokeError(null);
    try {
      await api.revokeToken(token.id);
      await queryClient.invalidateQueries({ queryKey: ["api-tokens"] });
    } catch (error) {
      setRevokeError(errorMessage(error));
    } finally {
      setRevokingId(null);
    }
  }

  if (!available) {
    return (
      <Card data-testid="tokens-placeholder">
        <CardHeader
          title="Sign-in & API tokens"
          description="API tokens are available when running the live local service."
        />
        <CardContent>
          <div
            role="note"
            className="flex items-start gap-3 rounded-xl border border-info/30 bg-info-soft p-3.5 text-[0.8125rem] leading-5 text-info-strong"
          >
            <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
            <p>
              This offline demo snapshot keeps its sign-in local to the browser. Token management
              enables automatically against the live API with authentication on.
            </p>
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card data-testid="tokens-card">
      <CardHeader
        title="API tokens"
        description="For scripts and integrations. Tokens are hashed at rest and can be revoked at any time."
      />
      <CardContent className="space-y-5">
        <form onSubmit={handleCreate} noValidate className="flex flex-wrap items-end gap-3">
          <div className="min-w-[14rem] flex-1">
            <label
              htmlFor="token-name"
              className="mb-1.5 block text-sm font-medium leading-5 text-text"
            >
              Token name
            </label>
            <Input
              id="token-name"
              name="token-name"
              placeholder="e.g. CI import script"
              maxLength={128}
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                setCreateError(null);
              }}
              disabled={creating}
            />
          </div>
          <Button
            type="submit"
            variant="primary"
            loading={creating}
            leftIcon={<Plus />}
            data-testid="token-create"
          >
            Create token
          </Button>
        </form>
        {createError ? (
          <p role="alert" className="text-sm text-danger">
            {createError}
          </p>
        ) : null}

        {created ? (
          <div
            role="status"
            data-testid="token-created"
            className="space-y-3 rounded-xl border border-border bg-raised/60 p-4"
          >
            <div className="flex items-start gap-2.5">
              <KeyRound aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-text">
                  Token “{created.name}” created
                </p>
                <p className="mt-0.5 text-xs leading-5 text-muted">
                  Copy this token now — it will not be shown again.
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setCreated(null)}
                data-testid="token-created-dismiss"
              >
                Dismiss
              </Button>
            </div>
            <code
              data-testid="token-created-value"
              className="block select-all break-all rounded-lg border border-border bg-surface px-3 py-2 font-mono text-xs text-text"
            >
              {created.token}
            </code>
          </div>
        ) : null}

        {revokeError ? (
          <p role="alert" className="text-sm text-danger">
            {revokeError}
          </p>
        ) : null}

        {tokensQuery.isPending ? (
          <div role="status" aria-live="polite" className="space-y-2">
            <span className="sr-only">Loading API tokens…</span>
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : tokensQuery.isError ? (
          <p role="alert" className="text-sm text-danger">
            {errorMessage(tokensQuery.error)}
          </p>
        ) : tokens.length === 0 ? (
          <EmptyState
            title="No API tokens yet"
            description="Create a token to call the API from a script. The plaintext value is shown only once."
          />
        ) : (
          <ul className="divide-y divide-border rounded-xl border border-border" data-testid="token-list">
            {tokens.map((token) => {
              const status = tokenStatus(token);
              const active = status.label === "Active";
              return (
                <li
                  key={token.id}
                  data-testid="token-row"
                  className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-medium text-text">{token.name}</span>
                      <Badge tone={status.tone}>{status.label}</Badge>
                    </div>
                    <p className="mt-0.5 text-xs leading-5 text-muted">
                      <code className="font-mono">{token.prefix}…</code> ·{" "}
                      {token.scopes.join(", ")} · created {fmtWhen(token.created_at)} · last used{" "}
                      {fmtWhen(token.last_used_at)}
                    </p>
                  </div>
                  {active ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      leftIcon={<Trash2 />}
                      loading={revokingId === token.id}
                      onClick={() => void handleRevoke(token)}
                      aria-label={`Revoke ${token.name}`}
                      data-testid="token-revoke"
                    >
                      Revoke
                    </Button>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
