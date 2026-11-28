import React from 'react';
import { KeyRound, ShieldAlert, ShieldCheck } from 'lucide-react';
import { Badge, Button, Dialog, Field, Input } from './ui';
import type { SignInResult } from '../contexts/AuthContext';

interface SignInDialogProps {
  open: boolean;
  onClose: () => void;
  signIn: (username: string, password: string) => Promise<SignInResult>;
  onSignedIn: (result: SignInResult) => void;
}

/**
 * In-app sign-in dialog. The full-page LoginGate handles the unauthenticated
 * case; this dialog lets a local dev session upgrade to a real JWT session
 * without leaving the cockpit.
 */
export const SignInDialog: React.FC<SignInDialogProps> = ({ open, onClose, signIn, onSignedIn }) => {
  const [username, setUsername] = React.useState('reviewer');
  const [password, setPassword] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!open) {
      setPassword('');
      setError(null);
      setBusy(false);
    }
  }, [open]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    const result = await signIn(username, password);
    setBusy(false);
    if (!result.ok) {
      setError(result.message ?? 'Sign-in failed');
      return;
    }
    onSignedIn(result);
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Sign in"
      description="Authenticate against POST /api/v1/auth/login. Sessions use a JWT plus an HttpOnly SameSite=Lax cookie."
      size="sm"
      footer={
        <>
          <Button variant="ghost" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" size="sm" type="submit" form="sign-in-form" loading={busy}>
            Sign in
          </Button>
        </>
      }
    >
      <form id="sign-in-form" onSubmit={submit} className="space-y-3">
        <div className="flex items-center gap-2">
          <span className="section-label">Session upgrade</span>
          <Badge variant="warning" size="xs" className="ml-auto">
            Local dev session
          </Badge>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Username" htmlFor="signin-username">
            <Input
              id="signin-username"
              data-autofocus
              name="username"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              placeholder="username"
              value={username}
              disabled={busy}
              onChange={(event) => setUsername(event.target.value)}
            />
          </Field>
          <Field label="Password" htmlFor="signin-password">
            <Input
              id="signin-password"
              name="password"
              type="password"
              autoComplete="current-password"
              placeholder="password"
              value={password}
              disabled={busy}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
        </div>

        {error && (
          <p
            role="alert"
            className="rounded-md border border-danger/40 bg-danger/10 px-2.5 py-2 text-[11px] leading-snug text-danger"
          >
            {error}
          </p>
        )}

        <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/10 px-2.5 py-2 text-[10.5px] leading-snug text-warning">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            You are currently on a local dev session. Signing in replaces it with a real RBAC
            session. If the auth API is unreachable the labelled dev session is kept so the cockpit
            stays usable offline.
          </span>
        </div>

        <div className="flex items-center gap-1.5 border-t border-border pt-2.5 text-[10px] text-fg-subtle">
          <KeyRound className="h-3 w-3 shrink-0" />
          <span>Your role (reviewer / admin) is assigned by the auth service.</span>
          <ShieldCheck className="ml-auto h-3 w-3 shrink-0 text-teal" />
        </div>
      </form>
    </Dialog>
  );
};
