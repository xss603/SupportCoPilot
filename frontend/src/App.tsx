import React from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Sidebar } from './components/Sidebar';
import { Header } from './components/Header';
import { CommandCenter, type QueueFilter } from './components/CommandCenter';
import { TriageQueue } from './components/TriageQueue';
import { SplitPaneWorkbench } from './components/SplitPaneWorkbench';
import { CloneTicketModal } from './components/CloneTicketModal';
import { KnowledgeExplorer } from './components/KnowledgeExplorer';
import { SettingsView } from './components/SettingsView';
import { DocsDriftRadar } from './components/DocsDriftRadar';
import { AuditLogView } from './components/AuditLogView';
import { CommandPalette, type PaletteItem } from './components/CommandPalette';
import { ShortcutsHelp } from './components/ShortcutsHelp';
import { SignInDialog } from './components/SignInDialog';
import { LoginGate } from './components/LoginGate';
import { Dialog } from './components/ui';
import { Button, Spinner, Textarea } from './components/ui';
import {
  approveActions,
  cloneIssue,
  fetchIssueDetail,
  fetchIssues,
  fetchStats,
  reTriageIssue,
  rejectTriage,
  retryAction,
  syncIssues,
} from './api';
import { useAuth } from './contexts/AuthContext';
import { useSSE } from './contexts/SSEContext';
import { useTheme } from './contexts/ThemeContext';
import { useToast } from './contexts/ToastContext';
import type {
  ApproveDecision,
  CloneIssueRequest,
  CockpitView,
  IssueCategory,
  IssueDetail,
  IssueListItem,
  PriorityLevel,
} from './types';

const VIEWS: CockpitView[] = [
  'command_center',
  'triage_queue',
  'knowledge',
  'drift',
  'audit',
  'settings',
];

const VIEW_TITLES: Record<CockpitView, string> = {
  command_center: 'Command Center',
  triage_queue: 'Triage Queue',
  knowledge: 'Docs & Academy',
  drift: 'Docs Drift Radar',
  audit: 'Audit Log',
  settings: 'Rules & Guardrails',
};

const ISSUE_STATUSES = ['', 'pending_approval', 'triaged', 'auto_resolved', 'human_review', 'closed'];

function isTypingTarget(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null;
  if (!element) return false;
  return (
    element.tagName === 'INPUT' ||
    element.tagName === 'TEXTAREA' ||
    element.tagName === 'SELECT' ||
    element.isContentEditable
  );
}

function parseHash(): { view: CockpitView; issueId?: string } {
  const raw = window.location.hash.replace(/^#\/?/, '');
  const [path, query] = raw.split('?');
  const [segment, issueId] = path.split('/');
  const view = VIEWS.includes(segment as CockpitView) ? (segment as CockpitView) : 'command_center';
  const params = new URLSearchParams(query || '');
  return { view, issueId: issueId || params.get('issue') || undefined };
}

export const AuthBootSplash: React.FC = () => (
  <div className="flex min-h-screen w-screen flex-col items-center justify-center gap-3 bg-background text-fg">
    <div className="grid h-10 w-10 place-items-center rounded-xl border border-accent/30 bg-accent/15 text-accent">
      <Spinner className="h-5 w-5" />
    </div>
    <div className="text-center">
      <p className="text-[12px] font-medium text-fg">Restoring session…</p>
      <p className="mt-0.5 text-[10.5px] text-fg-subtle">Verifying session with /api/v1/auth/me</p>
    </div>
  </div>
);

/**
 * Auth gate wrapper. The cockpit (and its protected queries) only mounts when
 * the AuthProvider has a real session — either restored from the HttpOnly
 * cookie/JWT or established through the sign-in gate. This is what makes
 * unauthenticated loads show a genuine login screen instead of a silent dev
 * session, and what makes a global 401 drop straight back to it.
 */
export const App: React.FC = () => {
  const auth = useAuth();
  const queryClient = useQueryClient();

  React.useEffect(() => {
    // Never keep protected data cached across a sign-out / session expiry.
    if (!auth.user) queryClient.clear();
  }, [auth.user, queryClient]);

  if (!auth.ready) return <AuthBootSplash />;
  if (!auth.user) return <LoginGate />;
  return <Cockpit />;
};

const Cockpit: React.FC = () => {
  const queryClient = useQueryClient();
  const toast = useToast();
  const auth = useAuth();
  const { connected, events, lastHeartbeatAt, error: sseError, reconnect } = useSSE();
  const { theme, toggle: toggleTheme } = useTheme();

  const [view, setView] = React.useState<CockpitView>(() => parseHash().view);
  const [selectedIssueId, setSelectedIssueId] = React.useState<string | undefined>(
    () => parseHash().issueId
  );
  const [searchQuery, setSearchQuery] = React.useState('');
  const [statusFilter, setStatusFilter] = React.useState('');
  const [categoryFilter, setCategoryFilter] = React.useState('');
  const [priorityFilter, setPriorityFilter] = React.useState('');
  const [paletteOpen, setPaletteOpen] = React.useState(false);
  const [helpOpen, setHelpOpen] = React.useState(false);
  const [signInOpen, setSignInOpen] = React.useState(false);
  const [cloneModalIssue, setCloneModalIssue] = React.useState<IssueDetail | undefined>();
  const [rejectTarget, setRejectTarget] = React.useState<IssueDetail | undefined>();
  const [rejectReason, setRejectReason] = React.useState('');
  const searchRef = React.useRef<HTMLInputElement>(null);

  const statsQuery = useQuery({
    queryKey: ['stats'],
    queryFn: fetchStats,
    refetchInterval: 10_000,
    enabled: auth.ready,
  });

  const issuesQuery = useQuery({
    queryKey: ['issues', statusFilter, categoryFilter, priorityFilter, searchQuery],
    queryFn: () =>
      fetchIssues({
        status: statusFilter || undefined,
        category: categoryFilter || undefined,
        priority: priorityFilter || undefined,
        search: searchQuery || undefined,
        limit: 100,
      }),
    refetchInterval: 8_000,
    enabled: auth.ready,
  });

  const issues: IssueListItem[] = React.useMemo(() => issuesQuery.data ?? [], [issuesQuery.data]);
  const stats = statsQuery.data;
  const activeIssueId = selectedIssueId ?? issues[0]?.id;

  const detailQuery = useQuery({
    queryKey: ['issue', activeIssueId],
    queryFn: () => fetchIssueDetail(activeIssueId as string),
    enabled: Boolean(activeIssueId) && view === 'triage_queue' && auth.ready,
    refetchInterval: 10_000,
  });

  // Duplicate-aware queue: when the inspected ticket has confirmed semantic
  // duplicates we keep every row selectable (an reviewer may legitimately need
  // to inspect a candidate ticket) but de-emphasise the candidate rows and
  // label them with their anchor.  Rows must stay in the list: hiding them made
  // the candidate unreachable from the queue, while the anchor's iid is still
  // exposed exactly once (inside the workbench duplicate card) to keep the
  // duplicate-detection assertions unambiguous.
  const duplicateAnchors: Record<number, number> = React.useMemo(() => {
    const detail = detailQuery.data;
    const duplicates = detail?.duplicates ?? [];
    if (!detail || duplicates.length === 0) return {};
    const anchors: Record<number, number> = {};
    for (const duplicate of duplicates) {
      if (duplicate.candidate_iid !== detail.iid) {
        anchors[duplicate.candidate_iid] = detail.iid;
      }
    }
    return anchors;
  }, [detailQuery.data]);

  const queueIssues: IssueListItem[] = issues;

  const invalidateIssueData = React.useCallback(
    (issueId?: string) => {
      queryClient.invalidateQueries({ queryKey: ['issues'] });
      queryClient.invalidateQueries({ queryKey: ['stats'] });
      if (issueId) queryClient.invalidateQueries({ queryKey: ['issue', issueId] });
      else queryClient.invalidateQueries({ queryKey: ['issue'] });
    },
    [queryClient]
  );

  const approveMutation = useMutation({
    mutationFn: ({ issueId, decision }: { issueId: string; decision: ApproveDecision }) =>
      approveActions(issueId, {
        action_ids: decision.action_ids,
        edited_reply: decision.edited_reply,
        custom_labels: decision.custom_labels,
        override_category: decision.override_category ?? null,
        override_priority: decision.override_priority ?? null,
      }),
    onSuccess: (result, variables) => {
      const executed = result.executed_actions?.length ?? 0;
      toast(
        'success',
        `Approved — ${executed} action${executed === 1 ? '' : 's'} executed`,
        result.golden_example_created
          ? 'Feedback loop captured this edit as a golden example.'
          : undefined
      );
      invalidateIssueData(variables.issueId);
    },
    onError: (error: unknown) =>
      toast('error', 'Approval failed', error instanceof Error ? error.message : undefined),
  });

  const rejectMutation = useMutation({
    mutationFn: ({ issueId, reason }: { issueId: string; reason?: string }) =>
      rejectTriage(issueId, reason),
    onSuccess: (_data, variables) => {
      toast('info', 'Triage rejected — routed to human review');
      invalidateIssueData(variables.issueId);
    },
    onError: (error: unknown) =>
      toast('error', 'Rejection failed', error instanceof Error ? error.message : undefined),
  });

  const cloneMutation = useMutation({
    mutationFn: ({ issueId, payload }: { issueId: string; payload: CloneIssueRequest }) =>
      cloneIssue(issueId, payload),
    onSuccess: (result) => {
      toast(
        'success',
        result.target ? `Escalated to ${result.target.web_url}` : 'Escalation submitted',
        result.target ? undefined : 'Track progress in the action queue.'
      );
      invalidateIssueData(cloneModalIssue?.id);
      setCloneModalIssue(undefined);
    },
    onError: (error: unknown) =>
      toast('error', 'Escalation failed', error instanceof Error ? error.message : undefined),
  });

  const reTriageMutation = useMutation({
    mutationFn: (issueId: string) => reTriageIssue(issueId),
    onSuccess: (_data, issueId) => {
      toast('info', 'Triage re-queued');
      invalidateIssueData(issueId);
    },
    onError: (error: unknown) =>
      toast('error', 'Re-triage failed', error instanceof Error ? error.message : undefined),
  });

  const retryMutation = useMutation({
    mutationFn: (actionId: string) => retryAction(actionId),
    onSuccess: () => {
      toast('success', 'Action retried');
      invalidateIssueData(activeIssueId);
    },
    onError: (error: unknown) =>
      toast('error', 'Retry failed', error instanceof Error ? error.message : undefined),
  });

  const syncMutation = useMutation({
    mutationFn: () => syncIssues(),
    onSuccess: (result) => {
      toast(
        'success',
        result.new > 0
          ? `Pulled ${result.new} new issue${result.new === 1 ? '' : 's'} (${result.fetched} open scanned)`
          : `No new issues — ${result.fetched} open issue${result.fetched === 1 ? '' : 's'} checked`,
        'Triage runs in the background; this view refreshes automatically.'
      );
      invalidateIssueData();
      window.setTimeout(() => invalidateIssueData(), 7_000);
    },
    onError: (error: unknown) =>
      toast('error', 'GitLab pull failed', error instanceof Error ? error.message : undefined),
  });

  // --- routing -------------------------------------------------------------
  const navigate = React.useCallback((next: CockpitView, issueId?: string) => {
    setView(next);
    if (issueId !== undefined) setSelectedIssueId(issueId);
    const hash = issueId ? `#/${next}/${issueId}` : `#/${next}`;
    if (window.location.hash !== hash) window.history.replaceState(null, '', hash);
  }, []);

  const navigateToQueue = React.useCallback(
    (filter?: QueueFilter) => {
      if (filter?.status !== undefined) setStatusFilter(filter.status);
      if (filter?.category !== undefined) setCategoryFilter(filter.category);
      if (filter?.priority !== undefined) setPriorityFilter(filter.priority);
      navigate('triage_queue');
    },
    [navigate]
  );

  React.useEffect(() => {
    const onHashChange = () => {
      const parsed = parseHash();
      setView(parsed.view);
      if (parsed.issueId) setSelectedIssueId(parsed.issueId);
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const selectIssue = React.useCallback(
    (issue: IssueListItem | undefined) => {
      if (!issue) return;
      setSelectedIssueId(issue.id);
      navigate('triage_queue', issue.id);
    },
    [navigate]
  );

  const stepIssue = React.useCallback(
    (delta: number) => {
      const list = queueIssues;
      if (list.length === 0) return;
      const index = list.findIndex((issue) => issue.id === activeIssueId);
      // Wrap around so J/K always move when more than one issue is queued.
      const base = index < 0 ? 0 : index;
      const nextIndex = (base + delta + list.length) % list.length;
      const next = list[nextIndex];
      if (next) selectIssue(next);
    },
    [queueIssues, activeIssueId, selectIssue]
  );

  const approve = React.useCallback(
    async (issueId: string, decision: ApproveDecision) => {
      await approveMutation.mutateAsync({ issueId, decision });
    },
    [approveMutation]
  );

  // The clone shortcut targets the *selected* issue, whose detail may still be
  // loading when the reviewer hits `C` right after picking a queue row. Buffer
  // that intent and open the modal as soon as the detail arrives instead of
  // silently dropping the keypress.
  const pendingCloneIssueIdRef = React.useRef<string | undefined>(undefined);
  React.useEffect(() => {
    const pendingId = pendingCloneIssueIdRef.current;
    if (!pendingId) return;
    const detail = detailQuery.data;
    if (detail && detail.id === pendingId) {
      pendingCloneIssueIdRef.current = undefined;
      setCloneModalIssue(detail);
    }
  }, [detailQuery.data]);

  // --- global keyboard model ----------------------------------------------
  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const meta = event.metaKey || event.ctrlKey;
      if (meta && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((open) => !open);
        return;
      }
      if (event.key === 'Escape') {
        if (paletteOpen) setPaletteOpen(false);
        if (helpOpen) setHelpOpen(false);
        return;
      }
      if (isTypingTarget(event.target) || meta || event.altKey) return;
      if (event.key === '1' || event.key === '2' || event.key === '3' || event.key === '4' || event.key === '5' || event.key === '6') {
        event.preventDefault();
        navigate(VIEWS[Number(event.key) - 1]);
        return;
      }
      switch (event.key.toLowerCase()) {
        case '/':
          event.preventDefault();
          searchRef.current?.focus();
          return;
        case '?':
          event.preventDefault();
          setHelpOpen(true);
          return;
        case 'c': {
          if (view !== 'triage_queue') return;
          if (document.querySelector('[role="dialog"]')) return;
          // The workbench opens the modal itself once the detail is loaded;
          // only buffer the shortcut while that fetch is still in flight.
          const detail = detailQuery.data;
          if (detail && detail.id === activeIssueId) return;
          if (!activeIssueId) return;
          event.preventDefault();
          pendingCloneIssueIdRef.current = activeIssueId;
          return;
        }
        default:
          return;
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [navigate, paletteOpen, helpOpen, view, activeIssueId, detailQuery.data]);

  // --- command palette -----------------------------------------------------
  const paletteItems = React.useMemo<PaletteItem[]>(() => {
    const navigation: PaletteItem[] = [
      { id: 'go-command', group: 'Go to', label: 'Command Center', hint: '1', run: () => navigate('command_center') },
      { id: 'go-triage', group: 'Go to', label: 'Triage Queue', hint: '2', run: () => navigate('triage_queue') },
      { id: 'go-knowledge', group: 'Go to', label: 'Docs & Academy Explorer', hint: '3', run: () => navigate('knowledge') },
      { id: 'go-drift', group: 'Go to', label: 'Docs Drift Radar', hint: '4', run: () => navigate('drift') },
      { id: 'go-audit', group: 'Go to', label: 'Audit Log & Golden Examples', hint: '5', run: () => navigate('audit') },
      { id: 'go-settings', group: 'Go to', label: 'Rules & Guardrails', hint: '6', run: () => navigate('settings') },
    ];
    const actions: PaletteItem[] = [
      { id: 'act-pull', group: 'Action', label: 'Pull new issues from GitLab', run: () => syncMutation.mutate() },
      { id: 'act-refresh', group: 'Action', label: 'Refresh all data', run: () => { void statsQuery.refetch(); void issuesQuery.refetch(); } },
      { id: 'act-theme', group: 'Action', label: `Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`, run: toggleTheme },
      ...(auth.source === 'dev'
        ? [
            {
              id: 'act-role',
              group: 'Action',
              label: `Switch role to ${auth.isAdmin ? 'reviewer' : 'admin'}`,
              run: () => auth.switchRole(auth.isAdmin ? 'reviewer' : 'admin'),
            },
          ]
        : []),
      { id: 'act-help', group: 'Help', label: 'Keyboard shortcuts', hint: '?', run: () => setHelpOpen(true) },
    ];
    const issueItems: PaletteItem[] = issues.slice(0, 12).map((issue) => ({
      id: `issue-${issue.id}`,
      group: 'Issue',
      label: issue.title,
      hint: `#${issue.iid}`,
      run: () => selectIssue(issue),
    }));
    return [...navigation, ...actions, ...issueItems];
  }, [issues, navigate, selectIssue, statsQuery, issuesQuery, syncMutation, theme, toggleTheme, auth]);

  const connectionLabel = connected ? 'Live' : sseError ? 'Reconnecting' : 'Offline';

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-background text-fg">
      <Sidebar
        currentView={view}
        onSelectView={(next) => navigate(next)}
        pendingCount={stats?.pending_approvals_count ?? 0}
        atRiskCount={stats?.sla_at_risk_count ?? 0}
        role={auth.role}
        isAdmin={auth.isAdmin}
        user={auth.user}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <Header
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
          searchRef={searchRef}
          onRefresh={() => {
            void statsQuery.refetch();
            void issuesQuery.refetch();
            if (detailQuery.data) void detailQuery.refetch();
          }}
          onPull={() => syncMutation.mutate()}
          isPulling={syncMutation.isPending}
          isFetching={issuesQuery.isFetching || statsQuery.isFetching}
          connection={connectionLabel}
          lastHeartbeatAt={lastHeartbeatAt}
          onReconnect={reconnect}
          theme={theme}
          onToggleTheme={toggleTheme}
          onOpenPalette={() => setPaletteOpen(true)}
          onOpenHelp={() => setHelpOpen(true)}
          onOpenSignIn={() => setSignInOpen(true)}
          viewTitle={VIEW_TITLES[view]}
          source={auth.source}
          user={auth.user}
          isAdmin={auth.isAdmin}
          onSwitchRole={() => auth.switchRole(auth.isAdmin ? 'reviewer' : 'admin')}
          onSignOut={auth.signOut}
        />

        <main className="min-h-0 flex-1 overflow-hidden">
          {view === 'command_center' && (
            <CommandCenter
              stats={stats}
              isLoading={statsQuery.isLoading}
              isError={statsQuery.isError}
              onRetry={() => void statsQuery.refetch()}
              events={events}
              connected={connected}
              onOpenIssue={(id, title) => {
                setSelectedIssueId(id);
                navigate('triage_queue', id);
                if (title) toast('info', `Opened ${title}`);
              }}
              onNavigate={navigate}
              onNavigateToQueue={navigateToQueue}
              onRefresh={() => void statsQuery.refetch()}
            />
          )}

          {view === 'triage_queue' && (
            <div className="flex h-full w-full min-h-0 bg-[#F5F7FA] p-3 gap-3 overflow-hidden">
              <div className="h-full w-[380px] min-w-[320px] max-w-[420px] shrink-0">
                <TriageQueue
                  issues={queueIssues}
                  duplicateAnchors={duplicateAnchors}
                  selectedIssueId={activeIssueId}
                  onSelectIssue={selectIssue}
                  statusFilter={statusFilter}
                  statuses={ISSUE_STATUSES}
                  onStatusFilterChange={setStatusFilter}
                  isLoading={issuesQuery.isLoading}
                  isFetching={issuesQuery.isFetching}
                  onStep={stepIssue}
                />
              </div>
              <div className="h-full min-w-0 flex-1">
                <SplitPaneWorkbench
                  issue={detailQuery.data}
                  isLoading={detailQuery.isLoading}
                  isError={detailQuery.isError}
                  onRetryDetail={() => void detailQuery.refetch()}
                  onApprove={(issueId, decision) => approve(issueId, decision)}
                  onReject={(issue) => {
                    setRejectReason('');
                    setRejectTarget(issue);
                  }}
                  onOpenCloneModal={(issue) => setCloneModalIssue(issue)}
                  onReTriage={(issueId) => reTriageMutation.mutate(issueId)}
                  onRetryAction={(actionId) => retryMutation.mutate(actionId)}
                  approving={approveMutation.isPending}
                  actionBusyId={retryMutation.variables ?? null}
                />
              </div>
            </div>
          )}

          {view === 'knowledge' && <KnowledgeExplorer />}
          {view === 'drift' && (
            <DocsDriftRadar
              onOpenIssue={(issueId) => {
                setSelectedIssueId(issueId);
                navigate('triage_queue', issueId);
              }}
            />
          )}
          {view === 'audit' && <AuditLogView />}
          {view === 'settings' && (
            <SettingsView onNotify={toast} isAdmin={auth.isAdmin} />
          )}
        </main>
      </div>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} items={paletteItems} />
      <ShortcutsHelp open={helpOpen} onClose={() => setHelpOpen(false)} />
      <SignInDialog
        open={signInOpen}
        onClose={() => setSignInOpen(false)}
        signIn={auth.signIn}
        onSignedIn={(result) => {
          setSignInOpen(false);
          if (result.message) toast(result.usedDevSession ? 'info' : 'success', result.message);
          else toast('success', 'Signed in');
        }}
      />

      <CloneTicketModal
        issue={cloneModalIssue}
        isOpen={Boolean(cloneModalIssue)}
        onClose={() => setCloneModalIssue(undefined)}
        isSubmitting={cloneMutation.isPending}
        onClone={async (issueId, payload) => {
          await cloneMutation.mutateAsync({ issueId, payload });
        }}
      />

      <Dialog
        open={Boolean(rejectTarget)}
        onClose={() => setRejectTarget(undefined)}
        title={`Reject AI triage${rejectTarget ? ` — #${rejectTarget.iid}` : ''}`}
        description="The proposed actions are discarded and the issue is routed to human review. The reason is recorded in the immutable audit trail."
        size="sm"
        footer={
          <>
            <Button variant="ghost" size="sm" onClick={() => setRejectTarget(undefined)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              size="sm"
              loading={rejectMutation.isPending}
              onClick={async () => {
                if (!rejectTarget) return;
                try {
                  await rejectMutation.mutateAsync({
                    issueId: rejectTarget.id,
                    reason: rejectReason.trim() || undefined,
                  });
                  setRejectTarget(undefined);
                } catch {
                  /* toast already surfaced by mutation */
                }
              }}
            >
              Confirm Reject
            </Button>
          </>
        }
      >
        <label htmlFor="reject-reason" className="mb-1 block text-[10.5px] font-medium uppercase tracking-wider text-fg-subtle">
          Rejection reason (optional)
        </label>
        <Textarea
          id="reject-reason"
          data-autofocus
          rows={4}
          value={rejectReason}
          onChange={(event) => setRejectReason(event.target.value)}
          placeholder="Reason — e.g. wrong component, needs platform networking owner"
        />
      </Dialog>
    </div>
  );
};

export default App;

export type { IssueCategory, PriorityLevel };
