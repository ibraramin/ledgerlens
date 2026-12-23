import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  FileStack,
  FlaskConical,
  Info,
  Lock,
  Mail,
  Moon,
  ScanLine,
  Search,
  ShieldCheck,
  Sun,
} from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { IS_DEMO } from "../data/mode";
import { useTheme } from "../theme";
import {
  BrandMark,
  Button,
  Field,
  FormErrorSummary,
  Input,
  type ErrorSummaryItem,
} from "../components/ui";

const EMAIL_ID = "login-email";
const PASSWORD_ID = "login-password";
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const DEMO_EMAIL = "demo@ledgerlens.local";
const DEMO_PASSWORD = "demo";

const PROOF_POINTS = [
  { icon: FileStack, text: "PDF, scans, XLSX and CSV" },
  { icon: ScanLine, text: "Field-level evidence with confidence" },
  { icon: Search, text: "Keyword, semantic and hybrid search" },
] as const;

interface FieldErrors {
  email?: string;
  password?: string;
}

/**
 * Sign-in page. Two-panel card: brand panel (ink surface, tagline, proof
 * points, sample evidence chip) + form panel. Live mode signs in against the
 * local API (`POST /api/v1/auth/login`); demo mode keeps a local snapshot stub.
 */
export default function LoginPage() {
  const { isAuthenticated, login } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const { theme, toggleTheme } = useTheme();

  const [email, setEmail] = useState(IS_DEMO ? DEMO_EMAIL : "");
  const [password, setPassword] = useState(IS_DEMO ? DEMO_PASSWORD : "");
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [attempt, setAttempt] = useState(0);

  // Where to go after signing in: the protected page that sent us here, else the dashboard.
  const from = (location.state as { from?: { pathname?: string; search?: string } } | null)?.from;
  const fromPath = from?.pathname;
  const target = fromPath && fromPath !== "/login" ? `${fromPath}${from?.search ?? ""}` : "/";

  // Already signed in (or just signed in): leave the login screen.
  if (isAuthenticated) return <Navigate to={target} replace />;

  const themeLabel = theme === "dark" ? "Switch to light theme" : "Switch to dark theme";

  const summaryErrors: ErrorSummaryItem[] = [
    ...(formError ? [{ message: formError }] : []),
    ...(fieldErrors.email ? [{ fieldId: EMAIL_ID, message: fieldErrors.email }] : []),
    ...(fieldErrors.password ? [{ fieldId: PASSWORD_ID, message: fieldErrors.password }] : []),
  ];

  const clearFieldError = (field: keyof FieldErrors) => {
    setFieldErrors((previous) => {
      if (!previous[field]) return previous;
      return { ...previous, [field]: undefined };
    });
  };

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;

    const nextErrors: FieldErrors = {};
    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      nextErrors.email = "Enter your work email";
    } else if (!EMAIL_PATTERN.test(trimmedEmail)) {
      nextErrors.email = "Enter an email address in the correct format, like name@company.com";
    }
    if (!password) {
      nextErrors.password = "Enter your password";
    }

    setFieldErrors(nextErrors);
    setFormError(null);
    setAttempt((value) => value + 1);

    if (nextErrors.email || nextErrors.password) return;

    setSubmitting(true);
    try {
      await login(trimmedEmail, password);
      navigate(target, { replace: true });
    } catch (error) {
      const fallback =
        "Couldn't sign you in — the local service didn't respond. Your details are still here. Try again.";
      setFormError(error instanceof Error && error.message.trim() ? error.message : fallback);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="relative min-h-dvh overflow-hidden bg-bg">
      {/* Canvas atmosphere: dot grid fading from the top + a soft accent wash. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-dots opacity-70 [mask-image:radial-gradient(ellipse_at_top,black,transparent_72%)]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-48 left-1/2 h-[34rem] w-[56rem] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,color-mix(in_oklab,var(--accent)_16%,transparent),transparent)] blur-2xl"
      />

      <button
        type="button"
        onClick={toggleTheme}
        aria-label={themeLabel}
        title={themeLabel}
        className="absolute right-4 top-4 z-20 inline-flex h-10 w-10 items-center justify-center rounded-lg text-muted transition-colors hover:bg-raised hover:text-text sm:right-6 sm:top-6"
      >
        {theme === "dark" ? (
          <Sun aria-hidden="true" className="h-[18px] w-[18px]" />
        ) : (
          <Moon aria-hidden="true" className="h-[18px] w-[18px]" />
        )}
      </button>

      <div className="relative mx-auto flex min-h-dvh w-full max-w-6xl flex-col justify-center px-4 py-8 sm:px-6 lg:px-8 lg:py-12">
        {/* Compact brand header below lg (the ink panel is hidden there). */}
        <div className="mb-6 flex items-center gap-3 lg:hidden">
          <BrandMark className="ll-mark-shadow h-10 w-10" />
          <div className="min-w-0">
            <p className="font-display text-2xl font-semibold leading-none tracking-[-0.01em] text-text">
              LedgerLens
            </p>
            <p className="mt-1.5 text-[0.8125rem] leading-5 text-muted">
              Turns invoice PDFs into checked, searchable records — locally.
            </p>
          </div>
        </div>

        <div className="grid overflow-hidden rounded-3xl border border-border bg-surface shadow-lift lg:grid-cols-[1.06fr_1fr]">
          {/* ------------------------------------------------------------------
              Brand panel (>= lg): ink surface, editorial serif headline,
              three proof points and a sample evidence chip from the vocabulary.
             ------------------------------------------------------------------ */}
          <section
            data-surface="ink"
            aria-label="About LedgerLens"
            className="relative hidden min-h-[41rem] flex-col overflow-hidden bg-sidebar text-sidebar-fg lg:flex"
          >
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 bg-grid-ink opacity-80 [mask-image:linear-gradient(to_bottom,black,transparent_88%)]"
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -right-24 -top-28 h-[28rem] w-[28rem] rounded-full bg-[radial-gradient(closest-side,rgb(99_102_241/0.45),transparent)]"
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -bottom-32 -left-20 h-[24rem] w-[24rem] rounded-full bg-[radial-gradient(closest-side,rgb(56_189_248/0.16),transparent)]"
            />

            <div className="relative flex items-center gap-3 px-10 pt-10">
              <BrandMark className="ll-mark-shadow h-9 w-9" />
              <span className="font-display text-[1.55rem] font-semibold leading-none tracking-[-0.01em] text-white">
                LedgerLens
              </span>
              <span className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[0.6875rem] font-medium uppercase tracking-[0.14em] text-sidebar-muted">
                <Lock aria-hidden="true" className="h-3 w-3" />
                Local-first
              </span>
            </div>

            <div className="relative flex flex-1 flex-col justify-center px-10 py-10">
              <p className="text-[0.6875rem] font-semibold uppercase tracking-[0.18em] text-sidebar-accent">
                Accounts payable review console
              </p>
              <p className="mt-4 max-w-[30rem] text-balance font-display text-[2.5rem] font-medium leading-[1.1] tracking-[-0.015em] text-white">
                Turns invoice PDFs into checked, searchable records — locally.
              </p>
              <p className="mt-5 max-w-md text-[0.9375rem] leading-7 text-sidebar-muted">
                Every extracted field keeps its source page and confidence, so you can check the values that
                matter before anything reaches your ledger.
              </p>

              <ul className="mt-8 space-y-3.5 text-[0.9375rem] text-sidebar-fg">
                {PROOF_POINTS.map(({ icon: Icon, text }) => (
                  <li key={text} className="flex items-center gap-3">
                    <span
                      aria-hidden="true"
                      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-white/[0.05] text-sidebar-accent"
                    >
                      <Icon className="h-4 w-4" />
                    </span>
                    <span>{text}</span>
                  </li>
                ))}
              </ul>
            </div>

            {/* Decorative sample evidence — aria-hidden so it is never mistaken for live data. */}
            <div className="relative px-10 pb-10">
              <div
                aria-hidden="true"
                className="rounded-xl border border-white/10 bg-white/[0.045] p-4 shadow-[0_18px_50px_-24px_rgb(0_0_0/0.65)]"
              >
                <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
                  <div>
                    <p className="text-[0.6875rem] font-medium uppercase tracking-[0.14em] text-sidebar-muted">
                      Total (incl. tax) · Sample invoice
                    </p>
                    <p className="tabular mt-1.5 text-xl font-semibold tracking-[-0.01em] text-white">
                      $1,210.00 <span className="ml-1 text-xs font-normal text-sidebar-muted">USD</span>
                    </p>
                  </div>
                  <div className="flex flex-col items-start gap-1.5">
                    <span className="tabular inline-flex items-center gap-1.5 rounded-md border border-emerald-400/25 bg-emerald-400/10 px-2 py-0.5 text-xs font-medium leading-5 text-emerald-300">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      92% · High confidence
                    </span>
                    <span className="text-[0.6875rem] leading-4 text-sidebar-muted">Source: page 2</span>
                  </div>
                </div>
              </div>
              <p className="mt-5 flex items-center gap-2 text-xs leading-5 text-sidebar-muted">
                <ShieldCheck aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                Runs on your machine. No document leaves the device.
              </p>
            </div>
          </section>

          {/* ------------------------------------------------------------------
              Form panel
             ------------------------------------------------------------------ */}
          <section
            aria-labelledby="login-heading"
            className="flex flex-col justify-center px-6 py-10 sm:px-10 lg:px-12 lg:py-12"
          >
            <div className="mx-auto w-full max-w-sm">
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-accent">Review console</p>
              <h1
                id="login-heading"
                className="mt-2 text-[1.75rem] font-semibold leading-tight tracking-[-0.025em] text-text"
              >
                Sign in
              </h1>
              <p className="mt-2 text-[0.9375rem] leading-6 text-muted">
                Open your workspace to upload invoices, check extracted fields and approve records.
              </p>

              {IS_DEMO ? (
                <div className="mt-6 flex items-start gap-3 rounded-xl border border-info/30 bg-info-soft p-3.5 text-[0.8125rem] leading-5 text-info-strong">
                  <FlaskConical aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                  <p>
                    <span className="font-semibold">Demo mode</span> — any email and password opens the local
                    snapshot.
                  </p>
                </div>
              ) : (
                <div className="mt-6 flex items-start gap-3 rounded-xl border border-info/30 bg-info-soft p-3.5 text-[0.8125rem] leading-5 text-info-strong">
                  <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                  <p>
                    Sign in with the local admin account configured for this deployment
                    (<code className="font-mono text-[0.75rem]">LL_ADMIN_EMAIL</code> /{" "}
                    <code className="font-mono text-[0.75rem]">LL_ADMIN_PASSWORD</code>). Sessions use
                    short-lived JWT access tokens stored in this browser.
                  </p>
                </div>
              )}

              <FormErrorSummary errors={summaryErrors} focusKey={attempt} className="mt-5" />

              <form onSubmit={handleSubmit} noValidate className="mt-6 space-y-5">
                <Field id={EMAIL_ID} label="Work email" error={fieldErrors.email}>
                  <Input
                    name="email"
                    type="email"
                    autoComplete="username"
                    inputMode="email"
                    autoCapitalize="none"
                    spellCheck={false}
                    autoFocus
                    leadingIcon={<Mail />}
                    value={email}
                    onChange={(event) => {
                      setEmail(event.target.value);
                      clearFieldError("email");
                    }}
                    disabled={submitting}
                  />
                </Field>

                <Field id={PASSWORD_ID} label="Password" error={fieldErrors.password}>
                  <Input
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    leadingIcon={<Lock />}
                    value={password}
                    onChange={(event) => {
                      setPassword(event.target.value);
                      clearFieldError("password");
                    }}
                    disabled={submitting}
                    trailingSlot={
                      <button
                        type="button"
                        onClick={() => setShowPassword((value) => !value)}
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        aria-pressed={showPassword}
                        disabled={submitting}
                        className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted transition-colors hover:bg-raised hover:text-text disabled:opacity-50"
                      >
                        {showPassword ? (
                          <EyeOff aria-hidden="true" className="h-4 w-4" />
                        ) : (
                          <Eye aria-hidden="true" className="h-4 w-4" />
                        )}
                      </button>
                    }
                  />
                </Field>

                <Button
                  type="submit"
                  size="lg"
                  fullWidth
                  loading={submitting}
                  loadingLabel="Signing in…"
                  rightIcon={<ArrowRight />}
                >
                  Sign in
                </Button>
              </form>

              <p className="mt-6 flex items-start gap-2 text-xs leading-5 text-muted">
                <ShieldCheck aria-hidden="true" className="mt-px h-3.5 w-3.5 shrink-0" />
                Local-first by design — documents and edits stay on this machine.
              </p>
            </div>
          </section>
        </div>

        <p className="mt-6 text-center text-xs text-muted">
          LedgerLens v0.1.0 · Preview build · No invoice data leaves this device.
        </p>
      </div>
    </div>
  );
}
