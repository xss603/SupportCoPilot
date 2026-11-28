import React from 'react';
import {
  BookOpen,
  Inbox,
  LayoutDashboard,
  Radar,
  ScrollText,
  Settings,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import { cn, initials } from '../lib/utils';
import type { AuthUser, CockpitView, UserRole } from '../types';

interface SidebarProps {
  currentView: CockpitView;
  onSelectView: (view: CockpitView) => void;
  pendingCount: number;
  atRiskCount: number;
  role: UserRole;
  isAdmin: boolean;
  user: AuthUser | null;
}

type CountKind = 'pending' | 'atRisk';

interface NavItem {
  id: CockpitView;
  label: string;
  icon: React.ElementType;
  /** Keyboard view-switch hint (1–6), revealed on hover like a pro tool. */
  hint: string;
  countKind?: CountKind;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    label: 'Operate',
    items: [
      {
        id: 'command_center',
        label: 'Command Center',
        icon: LayoutDashboard,
        hint: '1',
        countKind: 'atRisk',
      },
      {
        id: 'triage_queue',
        label: 'Triage Queue',
        icon: Inbox,
        hint: '2',
        countKind: 'pending',
      },
    ],
  },
  {
    label: 'Knowledge',
    items: [
      {
        id: 'knowledge',
        label: 'Docs & Academy',
        icon: BookOpen,
        hint: '3',
      },
      {
        id: 'drift',
        label: 'Docs Drift Radar',
        icon: Radar,
        hint: '4',
      },
    ],
  },
  {
    label: 'Govern',
    items: [
      {
        id: 'audit',
        label: 'Audit Log',
        icon: ScrollText,
        hint: '5',
      },
      {
        id: 'settings',
        label: 'Guardrails & Rules',
        icon: Settings,
        hint: '6',
      },
    ],
  },
];

const COUNT_STYLES: Record<CountKind, string> = {
  pending: 'bg-pink-soft text-pink',
  atRisk: 'bg-warning-soft text-warning',
};

export const Sidebar: React.FC<SidebarProps> = ({
  currentView,
  onSelectView,
  pendingCount,
  atRiskCount,
  role,
  isAdmin,
  user,
}) => {
  const displayName = user?.full_name || user?.username || 'Not signed in';

  return (
    <aside className="app-rail flex w-[260px] shrink-0 flex-col bg-sidebar">
      {/* Brand block — BankDash Fintech Logo */}
      <div className="flex h-16 items-center gap-3 border-b border-sidebar-border px-5">
        <div className="grid h-10 w-10 shrink-0 place-items-center rounded-2xl bg-accent text-white shadow-[0_4px_14px_rgba(45,96,255,0.35)]">
          <Zap className="h-5 w-5" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-base font-extrabold tracking-tight text-sidebar-fg">
            GitLab Triage
          </div>
          <div className="flex items-center gap-1.5 text-[11px] font-medium text-sidebar-muted">
            <span className="relative flex h-2 w-2 shrink-0" aria-hidden="true">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-teal opacity-75" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-teal" />
            </span>
            Platform Support Co-Pilot
          </div>
        </div>
      </div>

      <nav
        aria-label="Primary"
        className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 py-4"
      >
        {NAV_GROUPS.map((group) => (
          <div key={group.label}>
            <div className="px-3 pb-2 text-[10px] font-bold uppercase tracking-[0.14em] text-sidebar-muted">
              {group.label}
            </div>
            <div className="space-y-1">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = currentView === item.id;
                const count =
                  item.countKind === 'pending'
                    ? pendingCount
                    : item.countKind === 'atRisk'
                      ? atRiskCount
                      : 0;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectView(item.id)}
                    aria-current={active ? 'page' : undefined}
                    className={cn(
                      'group relative flex w-full items-center gap-3.5 rounded-xl px-3.5 py-2.5 text-left text-[13px] transition-all',
                      active
                        ? 'bg-accent-soft font-semibold text-accent shadow-sm'
                        : 'font-medium text-sidebar-muted hover:bg-muted/70 hover:text-sidebar-fg'
                    )}
                  >
                    {/* BankDash signature left vertical accent indicator bar */}
                    {active && (
                      <span
                        aria-hidden="true"
                        className="absolute -left-3 top-1/2 h-7 w-1.5 -translate-y-1/2 rounded-r-md bg-accent"
                      />
                    )}
                    <Icon
                      className={cn(
                        'h-4 w-4 shrink-0 transition-colors',
                        active ? 'text-accent' : 'text-sidebar-muted group-hover:text-sidebar-fg'
                      )}
                    />
                    <span className="min-w-0 flex-1 truncate">{item.label}</span>
                    {count > 0 && item.countKind && (
                      <span
                        className={cn(
                          'inline-flex h-5 min-w-[20px] items-center justify-center rounded-full px-1.5 text-[10px] font-bold tabular-nums',
                          COUNT_STYLES[item.countKind]
                        )}
                      >
                        {count > 99 ? '99+' : count}
                      </span>
                    )}
                    <span
                      aria-hidden="true"
                      className="w-4 shrink-0 text-center font-mono text-[10px] text-sidebar-muted opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
                    >
                      {item.hint}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* Footer: guardrails posture + signed-in account */}
      <div className="space-y-3 border-t border-sidebar-border p-3.5">
        <div className="rounded-2xl border border-border bg-background/60 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-semibold text-sidebar-fg">
              <ShieldCheck className="h-4 w-4 text-teal" />
              Guardrails
            </span>
            <span className="rounded-full bg-teal-soft px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-teal">
              Active
            </span>
          </div>
          <p className="mt-1 text-[11px] leading-snug text-sidebar-muted">
            Public comments & escalations require human approval.
          </p>
        </div>

        <div className="flex items-center gap-2.5 rounded-2xl border border-border bg-panel p-2 shadow-card">
          <div className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent text-xs font-bold text-white shadow-sm">
            {initials(displayName)}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-semibold text-sidebar-fg">{displayName}</div>
            <div className="truncate text-[10px] uppercase tracking-wider text-sidebar-muted">
              {isAdmin ? 'Admin' : 'Reviewer'}
            </div>
          </div>
          <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[10px] font-semibold text-sidebar-fg">
            {role}
          </span>
        </div>
      </div>
    </aside>
  );
};
