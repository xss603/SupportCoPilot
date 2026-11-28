import React from 'react';
import { Activity, KeyRound, Lock, ShieldCheck, User, Zap } from 'lucide-react';
import { Badge, Button, Field, Input } from './ui';
import { useAuth } from '../contexts/AuthContext';

/**
 * Full-page authentication gate. Shown whenever the app has no authenticated
 * session (bootstrap 401, expired token, or explicit sign-out).
 *
 * The field labels ("Username" / "Password") and the "Sign in" heading + submit
 * button are part of the accessibility contract used by the Playwright
 * acceptance helper, so keep them labelled and keep the names stable.
 */

const VALUE_PROPS: Array<{ icon: React.ElementType; title: string; body: string }> = [
  {
    icon: ShieldCheck,
    title: 'RBAC on every surface',
    body: 'reviewer and admin roles gate each view, action and rule write.',
  },
  {
    icon: Lock,
    title: 'Approval-gated mutations',
    body: 'Comments, labels and escalations wait for a human decision.',
  },
  {
    icon: Activity,
    title: 'Live pipeline',
    body: 'SSE streams ingestion → triage → approval without a refresh.',
  },
];

export const LoginGate: React.FC = () => {
  const { signIn } = useAuth();
  const [username, setUsername] = React.useState('reviewer');
  const [password, setPassword] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    const result = await signIn(username, password);
    if (!result.ok) {
      setBusy(false);
      setError(result.message ?? 'Sign-in failed. Check your credentials and try again.');
    }
    // On success the AuthProvider flips to an authenticated session and this
    // gate unmounts; no local state update is needed (or wanted).
  };

  return (
    <div className="flex min-h-screen w-screen overflow-hidden bg-background text-fg">
      {/* Brand panel — BankDash fintech identity */}
      <section className="app-rail relative hidden w-[46%] max-w-[620px] flex-col justify-between overflow-hidden p-10 lg:flex">
        <div className="relative">
          <div className="flex items-center gap-3">
            <div className="grid h-11 w-11 place-items-center rounded-2xl bg-accent text-white shadow-[0_4px_14px_rgba(45,96,255,0.35)]">
              <Zap className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="text-sm font-extrabold uppercase tracking-wider text-sidebar-fg">
                GitLab Triage
              </div>
              <div className="text-xs font-medium text-sidebar-muted">Platform Support Co-Pilot</div>
            </div>
          </div>

          <div className="mt-14 max-w-sm">
            <p className="text-xs font-bold uppercase tracking-wider text-accent">
              Operations Cockpit
            </p>
            <h2 className="mt-2 text-[30px] font-bold leading-[1.2] tracking-tight text-sidebar-fg">
              Triage GitLab support without breaking production.
            </h2>
            <p className="mt-3 text-xs leading-relaxed text-sidebar-muted">
              One workspace for the queue, the knowledge base, the docs drift radar and the
              audit trail — with guardrails on every mutation.
            </p>
          </div>

          <ul className="mt-9 space-y-3.5">
            {VALUE_PROPS.map((prop) => {
              const Icon = prop.icon;
              return (
                <li key={prop.title} className="flex items-start gap-3">
                  <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent">
                    <Icon className="h-4 w-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-xs font-bold text-sidebar-fg">
                      {prop.title}
                    </span>
                    <span className="block text-[11px] leading-snug text-sidebar-muted">
                      {prop.body}
                    </span>
                  </span>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="relative flex items-center gap-2 border-t border-sidebar-border/50 pt-4 font-mono text-[10px] text-sidebar-muted">
          <span className="h-1 w-1 rounded-full bg-sidebar-accent" aria-hidden="true" />
          <span>platform-support</span>
          <span aria-hidden="true" className="text-sidebar-accent/80">
            /
          </span>
          <span>RHEL-10 cockpit</span>
          <span aria-hidden="true" className="ml-auto">
            JWT · HttpOnly
          </span>
        </div>
      </section>

      {/* Sign-in column */}
      <section className="relative flex flex-1 items-center justify-center overflow-y-auto p-6">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-[radial-gradient(640px_420px_at_85%_-10%,rgb(var(--accent)/0.12),transparent_60%)]"
        />
        <div className="relative w-full max-w-[380px] animate-fade-in">
          <div className="mb-5 flex items-center gap-2.5 lg:hidden">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-gradient-to-br from-violet to-pink text-white ring-1 ring-white/20">
              <Zap className="h-4 w-4" />
            </div>
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-fg">
                GitLab Triage
              </div>
              <div className="text-[10px] text-fg-subtle">Platform Support Co-Pilot</div>
            </div>
          </div>

          <div className="surface overflow-hidden rounded-2xl p-7 shadow-card">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-fg-muted">Secure Access</span>
              <Badge variant="accent" size="xs">
                RBAC
              </Badge>
            </div>

            <h1 className="mt-3 text-2xl font-bold tracking-tight text-fg">Sign In</h1>
            <p className="mt-1 text-xs leading-snug text-fg-muted">
              Authenticate to reach the operations cockpit.
            </p>

            <form onSubmit={submit} className="mt-6 space-y-4" aria-label="Sign in">
              <Field label="Username" htmlFor="login-username">
                <div className="relative">
                  <User className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-muted" />
                  <Input
                    id="login-username"
                    name="username"
                    data-autofocus
                    autoComplete="username"
                    autoCapitalize="none"
                    spellCheck={false}
                    placeholder="username"
                    className="h-11 pl-10 text-xs"
                    value={username}
                    disabled={busy}
                    onChange={(event) => setUsername(event.target.value)}
                  />
                </div>
              </Field>

              <Field label="Password" htmlFor="login-password">
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-muted" />
                  <Input
                    id="login-password"
                    name="password"
                    type="password"
                    autoComplete="current-password"
                    placeholder="password"
                    className="h-11 pl-10 text-xs"
                    value={password}
                    disabled={busy}
                    onChange={(event) => setPassword(event.target.value)}
                  />
                </div>
              </Field>

              {error && (
                <p
                  role="alert"
                  className="rounded-xl border border-danger/30 bg-danger-soft px-3 py-2 text-xs leading-snug text-danger"
                >
                  {error}
                </p>
              )}

              <Button
                type="submit"
                variant="primary"
                size="md"
                loading={busy}
                className="mt-2 h-11 w-full justify-center rounded-xl text-xs font-semibold shadow-[0_4px_14px_rgba(45,96,255,0.3)]"
              >
                {busy ? 'Signing in…' : 'Sign In'}
              </Button>
            </form>

            <div className="mt-4 flex items-start gap-1.5 border-t border-border pt-3 text-[10px] leading-snug text-fg-subtle">
              <ShieldCheck className="mt-0.5 h-3 w-3 shrink-0 text-teal" />
              <span>
                Access is role-based (reviewer / admin). The JWT is mirrored in an HttpOnly{' '}
                <code className="rounded bg-muted px-1 font-mono">SameSite=Lax</code> cookie for
                cookie-authenticated requests and the live event stream.
              </span>
            </div>
          </div>

          <p className="mt-3 flex items-center justify-center gap-1.5 text-[10px] text-fg-subtle">
            <KeyRound className="h-3 w-3" />
            Credentials are managed by the platform auth service.
          </p>
        </div>
      </section>
    </div>
  );
};
