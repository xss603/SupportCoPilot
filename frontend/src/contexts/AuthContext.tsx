import React from 'react';
import {
  ApiError,
  clearAuthToken,
  fetchCurrentUser,
  getAuthToken,
  login as apiLogin,
  setUnauthorizedHandler,
} from '../api';
import type { AuthUser, UserRole } from '../types';

const DEV_ROLE_KEY = 'gitlab_support_dev_role';
/**
 * Set after an explicit sign-out. It suppresses a cookie-based session restore
 * on the next page load: `POST /api/v1/auth/login` writes an HttpOnly cookie, so
 * the SPA cannot clear it from JavaScript and would otherwise silently sign the
 * user back in on reload.
 */
const SIGNED_OUT_KEY = 'gitlab_support_signed_out';

type SessionSource = 'api' | 'dev';

export interface SignInResult {
  ok: boolean;
  message?: string;
  usedDevSession?: boolean;
}

interface AuthContextValue {
  user: AuthUser | null;
  role: UserRole;
  isAdmin: boolean;
  ready: boolean;
  source: SessionSource;
  signIn: (username: string, password: string) => Promise<SignInResult>;
  signOut: () => void;
  switchRole: (role: UserRole) => void;
}

const AuthContext = React.createContext<AuthContextValue | undefined>(undefined);

function devUser(role: UserRole): AuthUser {
  return {
    id: `dev-${role}`,
    username: role === 'admin' ? 'admin' : 'reviewer',
    full_name: role === 'admin' ? 'Dev Admin' : 'Dev Reviewer',
    email: `${role}@local.dev`,
    role,
  };
}

function readDevRole(): UserRole {
  try {
    return window.localStorage.getItem(DEV_ROLE_KEY) === 'admin' ? 'admin' : 'reviewer';
  } catch {
    return 'reviewer';
  }
}

function persistDevRole(role: UserRole): void {
  try {
    window.localStorage.setItem(DEV_ROLE_KEY, role);
  } catch {
    /* storage unavailable */
  }
}

function readSignedOut(): boolean {
  try {
    return window.localStorage.getItem(SIGNED_OUT_KEY) === '1';
  } catch {
    return false;
  }
}

function persistSignedOut(signedOut: boolean): void {
  try {
    if (signedOut) window.localStorage.setItem(SIGNED_OUT_KEY, '1');
    else window.localStorage.removeItem(SIGNED_OUT_KEY);
  } catch {
    /* storage unavailable */
  }
}

/** True when the auth service itself is missing (offline dev / mocked UI). */
function isAuthServiceUnavailable(error: unknown): boolean {
  if (error instanceof ApiError) {
    return error.status === 404 || error.status === 501;
  }
  // Fetch network failure (no HTTP status at all).
  return !(error instanceof ApiError);
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = React.useState<AuthUser | null>(null);
  const [source, setSource] = React.useState<SessionSource>('api');
  const [ready, setReady] = React.useState(false);

  // A 401 from any protected endpoint (query poll, mutation, SSE-backed fetch)
  // clears the local session so the app drops back to the login gate. The
  // handler is idempotent by construction: setting `user` to null twice is a
  // no-op for React and no redirects are issued, so there is no loop.
  React.useEffect(
    () =>
      setUnauthorizedHandler(() => {
        clearAuthToken();
        setUser(null);
        setSource('api');
      }),
    []
  );

  React.useEffect(() => {
    let cancelled = false;

    const bootstrap = async () => {
      const hasStoredToken = Boolean(getAuthToken());

      // Explicit sign-out wins over a lingering HttpOnly cookie, but a token
      // injected by tooling (e.g. the Playwright helper) is always honoured.
      if (!hasStoredToken && readSignedOut()) {
        if (!cancelled) {
          clearAuthToken();
          setUser(null);
          setSource('api');
          setReady(true);
        }
        return;
      }

      try {
        // Whether the JWT lives in localStorage or only in the HttpOnly cookie,
        // /auth/me is the source of truth for the session.
        const current = await fetchCurrentUser();
        if (cancelled) return;
        persistSignedOut(false);
        setUser(current);
        setSource('api');
      } catch (error) {
        if (cancelled) return;
        if (isAuthServiceUnavailable(error)) {
          // Auth service absent -> clearly labelled local dev session so the
          // cockpit stays usable against a mocked/offline backend.
          clearAuthToken();
          setUser(devUser(readDevRole()));
          setSource('dev');
        } else {
          // 401/403/5xx -> no silent session. Show the real login gate.
          clearAuthToken();
          setUser(null);
          setSource('api');
        }
      } finally {
        if (!cancelled) setReady(true);
      }
    };

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, []);

  const signIn = React.useCallback(
    async (rawUsername: string, password: string): Promise<SignInResult> => {
      const username = rawUsername.trim();
      if (!username || !password) {
        return { ok: false, message: 'Username and password are required.' };
      }
      try {
        const response = await apiLogin({ username, password });
        persistSignedOut(false);
        setUser(response.user);
        setSource('api');
        setReady(true);
        return { ok: true };
      } catch (error) {
        if (isAuthServiceUnavailable(error)) {
          // Only fall back when the auth service is genuinely absent (501/404/
          // network error) — never for 401 invalid credentials.
          const role: UserRole = /admin/i.test(username) ? 'admin' : 'reviewer';
          persistDevRole(role);
          persistSignedOut(false);
          setUser({ ...devUser(role), username });
          setSource('dev');
          setReady(true);
          return {
            ok: true,
            usedDevSession: true,
            message: 'Authentication service unavailable — signed in with a local dev session.',
          };
        }
        return {
          ok: false,
          message:
            error instanceof ApiError ? error.message : 'Could not reach the authentication service.',
        };
      }
    },
    []
  );

  const signOut = React.useCallback(() => {
    clearAuthToken();
    persistSignedOut(true);
    setUser(null);
    setSource('api');
    setReady(true);
  }, []);

  const switchRole = React.useCallback(
    (role: UserRole) => {
      // Live RBAC roles are minted by the auth service; local switching is a
      // dev-session-only affordance.
      if (source !== 'dev') return;
      persistDevRole(role);
      setUser(devUser(role));
    },
    [source]
  );

  const value = React.useMemo<AuthContextValue>(
    () => ({
      user,
      role: user?.role ?? 'reviewer',
      isAdmin: user?.role === 'admin',
      ready,
      source,
      signIn,
      signOut,
      switchRole,
    }),
    [user, ready, source, signIn, signOut, switchRole]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = (): AuthContextValue => {
  const value = React.useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside <AuthProvider>');
  return value;
};
