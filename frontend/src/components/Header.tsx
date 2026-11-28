import React from 'react';
import {
  Command,
  DownloadCloud,
  Keyboard,
  LogIn,
  LogOut,
  Moon,
  RefreshCw,
  Search,
  Sun,
  UserCog,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { cn, formatRelative, initials } from '../lib/utils';
import { Badge, Button, Kbd } from './ui';
import type { AuthUser } from '../types';
import type { ThemeMode } from '../contexts/ThemeContext';

interface HeaderProps {
  searchQuery: string;
  onSearchChange: (value: string) => void;
  searchRef: React.RefObject<HTMLInputElement>;
  onRefresh: () => void;
  onPull: () => void;
  isPulling: boolean;
  isFetching: boolean;
  connection: 'Live' | 'Reconnecting' | 'Offline';
  lastHeartbeatAt: number | null;
  onReconnect: () => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  onOpenPalette: () => void;
  onOpenHelp: () => void;
  onOpenSignIn: () => void;
  viewTitle: string;
  source: 'api' | 'dev';
  user: AuthUser | null;
  isAdmin: boolean;
  onSwitchRole: () => void;
  onSignOut: () => void;
}

export const Header: React.FC<HeaderProps> = ({
  searchQuery,
  onSearchChange,
  searchRef,
  onRefresh,
  onPull,
  isPulling,
  isFetching,
  connection,
  lastHeartbeatAt,
  onReconnect,
  theme,
  onToggleTheme,
  onOpenPalette,
  onOpenHelp,
  onOpenSignIn,
  viewTitle,
  source,
  user,
  isAdmin,
  onSwitchRole,
  onSignOut,
}) => {
  const [menuOpen, setMenuOpen] = React.useState(false);
  const menuRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    if (!menuOpen) return;
    const onClick = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) setMenuOpen(false);
    };
    document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, [menuOpen]);

  const live = connection === 'Live';
  const heartbeat = lastHeartbeatAt
    ? formatRelative(new Date(lastHeartbeatAt).toISOString())
    : null;

  return (
    <header className="relative z-20 flex h-16 shrink-0 items-center justify-between gap-4 border-b border-border bg-panel px-6">
      {/* BankDash Page Title */}
      <div className="flex min-w-0 items-center gap-3">
        <h1 className="truncate text-xl font-bold tracking-tight text-fg sm:text-2xl">
          {viewTitle}
        </h1>
      </div>

      {/* Center/Right BankDash Controls: Pill Search + Circular Actions */}
      <div className="flex shrink-0 items-center gap-2.5 sm:gap-3">
        {/* BankDash Pill Search Input */}
        <div className="relative w-48 sm:w-64 md:w-72">
          <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-muted" />
          <input
            ref={searchRef}
            id="global-search"
            type="search"
            value={searchQuery}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder="Search for something"
            aria-label="Search issues"
            aria-keyshortcuts="/"
            className="h-10 w-full rounded-full border border-transparent bg-background pl-10 pr-9 text-xs font-normal text-fg placeholder:text-fg-muted transition-all focus:border-border focus:bg-panel focus:outline-none focus:ring-2 focus:ring-accent/20"
          />
          <Kbd className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded-full border-none bg-muted px-1.5 text-[10px]">
            /
          </Kbd>
        </div>

        {/* SSE Live Status Pill */}
        <button
          type="button"
          onClick={onReconnect}
          title={
            live
              ? `Live SSE stream${heartbeat ? ` — heartbeat ${heartbeat}` : ''}`
              : 'Reconnect the live event stream'
          }
          aria-label={`Live stream status: ${connection}`}
          className={cn(
            'hidden h-10 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors md:flex',
            live
              ? 'border-teal/30 bg-teal-soft text-teal'
              : connection === 'Reconnecting'
                ? 'border-warning/30 bg-warning-soft text-warning'
                : 'border-danger/30 bg-danger-soft text-danger'
          )}
        >
          <span
            aria-hidden="true"
            className={cn(
              'h-2 w-2 rounded-full',
              live
                ? 'bg-teal shadow-[0_0_0_3px_rgb(var(--teal)/0.2)]'
                : connection === 'Reconnecting'
                  ? 'animate-pulse bg-warning'
                  : 'bg-danger'
            )}
          />
          {live ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
          <span className="font-mono text-[11px]">{connection}</span>
        </button>

        {/* Command Palette Button */}
        <button
          type="button"
          onClick={onOpenPalette}
          aria-label="Open command palette"
          title="Command palette (⌘K)"
          className="hidden h-10 w-10 items-center justify-center rounded-full bg-background text-fg-muted transition-all hover:bg-muted hover:text-accent lg:flex"
        >
          <Command className="h-4 w-4" />
        </button>

        {/* Keyboard Shortcuts */}
        <button
          type="button"
          onClick={onOpenHelp}
          aria-label="Keyboard shortcuts"
          title="Keyboard shortcuts (?)"
          className="hidden h-10 w-10 items-center justify-center rounded-full bg-background text-fg-muted transition-all hover:bg-muted hover:text-accent sm:flex"
        >
          <Keyboard className="h-4 w-4" />
        </button>

        {/* Theme Toggle (Circular Button) */}
        <button
          type="button"
          onClick={onToggleTheme}
          aria-label="Toggle theme"
          title="Toggle dark / light"
          className="flex h-10 w-10 items-center justify-center rounded-full bg-background text-fg-muted transition-all hover:bg-muted hover:text-accent"
        >
          {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </button>

        {/* Refresh Data Button */}
        <button
          type="button"
          onClick={onRefresh}
          disabled={isFetching}
          aria-label="Refresh Data"
          title="Refresh Data"
          className="flex h-10 w-10 items-center justify-center rounded-full bg-background text-fg-muted transition-all hover:bg-muted hover:text-accent disabled:opacity-50"
        >
          <RefreshCw className={cn('h-4 w-4', isFetching && 'animate-spin text-accent')} />
        </button>

        {/* Pull from GitLab Button (BankDash Accent Pill) */}
        <Button
          variant="primary"
          size="sm"
          onClick={onPull}
          loading={isPulling}
          title="Pull new issues from GitLab now"
          className="hidden h-10 rounded-full px-4 text-xs font-semibold shadow-[0_4px_12px_rgba(45,96,255,0.22)] sm:inline-flex"
        >
          {!isPulling && <DownloadCloud className="h-3.5 w-3.5" />}
          {isPulling ? 'Pulling…' : 'Pull from GitLab'}
        </Button>

        {/* User Avatar Menu */}
        <div className="relative" ref={menuRef}>
          <button
            type="button"
            onClick={() => setMenuOpen((open) => !open)}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            aria-label="Account and role menu"
            title={user?.full_name || user?.username || 'Account'}
            className="flex h-10 w-10 items-center justify-center rounded-full bg-accent-soft text-accent ring-2 ring-border/80 transition-all hover:ring-accent"
          >
            <span className="text-xs font-bold">
              {initials(user?.full_name || user?.username)}
            </span>
          </button>

          {menuOpen && (
            <div
              role="menu"
              className="absolute right-0 top-12 z-50 w-64 overflow-hidden rounded-2xl border border-border bg-panel shadow-pop animate-fade-in"
            >
              <div className="flex items-center gap-3 border-b border-border bg-muted/40 px-4 py-3">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-accent text-xs font-bold text-white shadow-md">
                  {initials(user?.full_name || user?.username)}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold text-fg">
                    {user?.full_name || user?.username || 'Not signed in'}
                  </div>
                  <div className="truncate text-[11px] text-fg-muted">@{user?.username}</div>
                </div>
                <Badge variant={isAdmin ? 'danger' : 'accent'} size="xs">
                  {user?.role ?? 'reviewer'}
                </Badge>
              </div>
              <div className="flex items-center gap-1.5 border-b border-border px-4 py-2.5 text-[11px] text-fg-muted">
                {source === 'api' ? (
                  <>
                    <span>Authenticated session</span>
                    <Badge variant="success" size="xs">
                      JWT
                    </Badge>
                  </>
                ) : (
                  <>
                    <span>Local dev session</span>
                    <Badge variant="warning" size="xs">
                      auth API unavailable
                    </Badge>
                  </>
                )}
              </div>
              <div className="p-1.5">
                {source === 'dev' && (
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => { onSwitchRole(); setMenuOpen(false); }}
                    className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs text-fg-muted hover:bg-muted hover:text-fg"
                  >
                    <UserCog className="h-4 w-4" />
                    Switch to {isAdmin ? 'reviewer' : 'admin'} role
                  </button>
                )}
                {source === 'dev' && (
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => { onOpenSignIn(); setMenuOpen(false); }}
                    className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs text-fg-muted hover:bg-muted hover:text-fg"
                  >
                    <LogIn className="h-4 w-4" />
                    Sign in with credentials…
                  </button>
                )}
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => { onSignOut(); setMenuOpen(false); }}
                  className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs text-danger hover:bg-danger-soft hover:text-danger"
                >
                  <LogOut className="h-4 w-4" />
                  Sign out
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </header>
  );
};
