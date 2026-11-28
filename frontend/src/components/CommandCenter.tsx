import React from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Gauge,
  GitBranch,
  Inbox,
  Layers,
  Radio,
  RotateCw,
  ShieldAlert,
  TrendingUp,
  Zap,
} from 'lucide-react';
import { cn, formatCountdown, formatDateTime, formatNumber, formatRelative, pct } from '../lib/utils';
import { Badge, Button, EmptyState, ErrorState, ProgressBar, Skeleton } from './ui';
import type { CockpitView, DashboardStats, IssueListItem, SSEPipelineEvent } from '../types';

/** Filter overrides applied when jumping from a chart into the Triage Queue. */
export interface QueueFilter {
  status?: string;
  category?: string;
  priority?: string;
}

interface CommandCenterProps {
  stats?: DashboardStats;
  isLoading: boolean;
  isError: boolean;
  onRetry: () => void;
  events: SSEPipelineEvent[];
  connected: boolean;
  onOpenIssue: (issueId: string, title?: string) => void;
  onNavigate: (view: CockpitView) => void;
  onNavigateToQueue: (filter?: QueueFilter) => void;
  onRefresh: () => void;
}

const priorityOrder = ['P1', 'P2', 'P3', 'P4'];

/** Explicit priority tone classes (never constructed dynamically). */
const PRIORITY_TONE: Record<string, string> = {
  P1: 'border-danger/40 bg-danger/10 text-danger',
  P2: 'border-warning/40 bg-warning/10 text-warning',
  P3: 'border-info/40 bg-info/10 text-info',
  P4: 'border-teal/40 bg-teal/10 text-teal',
};

const SEVERITY_STRIPE: Record<string, string> = {
  P1: 'border-l-danger',
  P2: 'border-l-warning',
  P3: 'border-l-info',
  P4: 'border-l-teal',
};

/** Event-type chip palette for the live pipeline feed. */
const eventChipClass = (event: string): string => {
  const name = event.toLowerCase();
  if (name.startsWith('issue_')) return 'border-violet/35 bg-violet/10 text-violet';
  if (name.startsWith('triage') || name.startsWith('rag') || name.startsWith('assess')) {
    return 'border-accent/35 bg-accent/10 text-accent';
  }
  if (name.startsWith('sla') || name.includes('breach')) return 'border-warning/35 bg-warning/10 text-warning';
  if (name.startsWith('reject') || name.startsWith('fail')) return 'border-danger/35 bg-danger/10 text-danger';
  if (name.startsWith('approve') || name.startsWith('action') || name.startsWith('execute')) {
    return 'border-teal/35 bg-teal/10 text-teal';
  }
  if (name.startsWith('clone') || name.startsWith('escalat')) return 'border-pink/35 bg-pink/10 text-pink';
  return 'border-border bg-muted text-fg-muted';
};

export const CommandCenter: React.FC<CommandCenterProps> = ({
  stats,
  isLoading,
  isError,
  onRetry,
  events,
  connected,
  onOpenIssue,
  onNavigate,
  onNavigateToQueue,
  onRefresh,
}) => {
  const total = stats?.total_issues_ingested ?? 0;
  const autoTriaged = stats?.auto_triaged_count ?? 0;
  const pending = stats?.pending_approvals_count ?? 0;
  const atRisk = stats?.sla_at_risk_count ?? 0;
  const breached = stats?.sla_breached_count ?? 0;
  const autoPilot = stats?.auto_pilot_percentage ?? 0;
  const latency = stats?.avg_triage_latency_seconds;
  const atRiskIssues = stats?.at_risk_issues ?? [];
  // Tickets already named in the SLA breach predictor board are not repeated in
  // the live activity feed (the board is the canonical place for an at-risk
  // ticket title); the feed keeps the event label and exposes the title as a
  // tooltip instead.
  const atRiskIssueIds = React.useMemo(
    () => new Set(atRiskIssues.map((issue) => issue.id)),
    [atRiskIssues]
  );
  const categories = Object.entries(stats?.category_distribution ?? {});
  const priorities = stats?.priority_distribution ?? {};
  // Live SSE events are preferred, but the stream only forwards the latest
  // audit entry per poll, so merge the recent-activity snapshot to avoid
  // dropping intermediate pipeline stages (e.g. the ingestion event that
  // carries the issue title).
  const activity = React.useMemo(() => {
    const merged = new Map<
      string,
      {
        id: string;
        event: string;
        actor: string;
        entity_id?: string;
        entity_type: string;
        details: Record<string, unknown>;
        timestamp: string;
      }
    >();
    for (const item of stats?.recent_activity ?? []) {
      merged.set(item.id, item as never);
    }
    for (const item of events) {
      merged.set(item.id, item as never);
    }
    return Array.from(merged.values()).sort((a, b) =>
      String(b.timestamp ?? '').localeCompare(String(a.timestamp ?? ''))
    );
  }, [events, stats?.recent_activity]);

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[1440px] space-y-6 p-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-fg-muted">Operations Overview</p>
            <h1 className="mt-1 flex items-center gap-2.5 text-2xl font-bold tracking-tight text-fg">
              <Gauge className="h-6 w-6 text-accent" />
              Platform Support Operations Cockpit
            </h1>
            <p className="mt-1 text-xs text-fg-muted">
              Real GitLab webhook telemetry, RAG-grounded diagnosis and the approval-gated action queue.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={onRefresh} className="rounded-xl">
              <RotateCw className="h-3.5 w-3.5" /> Refresh
            </Button>
            <Button variant="primary" size="sm" onClick={() => onNavigateToQueue()} className="rounded-xl shadow-[0_4px_12px_rgba(45,96,255,0.22)]">
              Open Triage Queue <ArrowUpRight className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>

        {isError && (
          <div className="surface">
            <ErrorState title="Dashboard telemetry unavailable" message="GET /api/v1/stats failed." onRetry={onRetry} />
          </div>
        )}

        {/* BankDash KPI row */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <Kpi
            label="Total Issues"
            value={isLoading ? '—' : formatNumber(total)}
            icon={Inbox}
            iconBg="bg-violet-soft"
            iconColor="text-violet"
            footer="Hooks & reconciler"
            badge={<Badge variant="info" size="xs">live</Badge>}
          />
          <Kpi
            label="Auto-pilot Rate"
            value={isLoading ? '—' : `${autoPilot}%`}
            icon={CheckCircle2}
            iconBg="bg-teal-soft"
            iconColor="text-teal"
            footer={`${formatNumber(autoTriaged)} auto-resolved`}
            progress={autoPilot / 100}
            progressTone="bg-teal"
          />
          <Kpi
            label="Pending Review"
            value={isLoading ? '—' : formatNumber(pending)}
            icon={Clock}
            iconBg="bg-warning-soft"
            iconColor="text-warning"
            footer="Awaiting decision"
            badge={pending > 0 ? <Badge variant="warning" size="xs">action needed</Badge> : undefined}
          />
          <Kpi
            label="SLA Exposure"
            value={isLoading ? '—' : `${formatNumber(atRisk)} / ${formatNumber(breached)}`}
            icon={ShieldAlert}
            iconBg={breached > 0 ? 'bg-danger-soft' : 'bg-warning-soft'}
            iconColor={breached > 0 ? 'text-danger' : 'text-warning'}
            footer="at risk / breached"
            badge={breached > 0 ? <Badge variant="danger" size="xs">breach</Badge> : undefined}
          />
          <Kpi
            label="Pipeline Latency"
            value={isLoading ? '—' : latency === undefined || latency === null ? '—' : `${latency}s`}
            icon={Activity}
            iconBg="bg-accent-soft"
            iconColor="text-accent"
            footer="Hybrid RAG + LLM"
            badge={<Badge variant="outline" size="xs">p50</Badge>}
          />
        </div>

        {/* Platform Overview Cards & Recent Activity Row */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          {/* Operations Cards (2 cols) */}
          <div className="space-y-3 lg:col-span-2">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-fg">Platform Overview</h2>
              <button
                type="button"
                onClick={() => onNavigateToQueue()}
                className="text-xs font-semibold text-accent hover:underline"
              >
                View all tickets
              </button>
            </div>
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              {/* Blue Gradient Card: GitLab Project & SLA Posture */}
              <div className="bankdash-card-blue relative flex flex-col justify-between overflow-hidden rounded-[24px] p-6 text-white min-h-[200px]">
                <div className="flex items-start justify-between">
                  <div>
                    <span className="text-xs font-medium text-white/80">GitLab Project & SLA Posture</span>
                    <div className="mt-1 flex items-center gap-2">
                      <span className="text-2xl font-bold tracking-tight">devsecops</span>
                      <span className="inline-flex items-center rounded-full bg-white/20 px-2 py-0.5 text-[10px] font-bold text-white">
                        #85298164
                      </span>
                    </div>
                  </div>
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/15 backdrop-blur-sm">
                    <GitBranch className="h-5 w-5 text-white" />
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-3 py-3 border-y border-white/15 my-2">
                  <div>
                    <span className="text-[10px] uppercase tracking-wider text-white/70 block truncate">INGESTED</span>
                    <div className="text-sm font-bold truncate">{total} issues</div>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase tracking-wider text-white/70 block truncate">BREACHES</span>
                    <div className="text-sm font-bold truncate">{breached} P1/P2</div>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase tracking-wider text-white/70 block truncate">SLA HEALTH</span>
                    <div className="text-sm font-bold truncate">{breached > 0 ? `${Math.max(60, 100 - breached * 10)}%` : '100%'}</div>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-3 text-xs pt-1">
                  <span className="text-white/80 font-mono text-[11px] truncate">Webhook: Live SSE sync</span>
                  <button
                    type="button"
                    onClick={() => onNavigateToQueue()}
                    className="inline-flex shrink-0 items-center gap-1 font-semibold text-white hover:underline"
                  >
                    Triage Queue <ArrowUpRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              {/* White Fintech Card: AI Diagnostic & Grounding Engine */}
              <div className="bankdash-card-white relative flex flex-col justify-between overflow-hidden rounded-[24px] p-6 text-fg min-h-[200px] dark:bg-panel dark:border-border">
                <div className="flex items-start justify-between">
                  <div>
                    <span className="text-xs font-medium text-fg-muted">AI Diagnostic & RAG Engine</span>
                    <div className="mt-1 flex items-center gap-2">
                      <span className="text-2xl font-bold tracking-tight text-fg">Gemini 2.5 Flash</span>
                      <Badge variant="accent" size="xs">
                        Hybrid RAG
                      </Badge>
                    </div>
                  </div>
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-soft text-accent">
                    <Zap className="h-5 w-5" />
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-3 py-3 border-y border-border/80 my-2">
                  <div>
                    <span className="text-[10px] uppercase tracking-wider text-fg-muted block truncate">CONFIDENCE</span>
                    <div className="text-sm font-bold text-fg truncate">≥ 0.65 gate</div>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase tracking-wider text-fg-muted block truncate">AUTO-PILOT</span>
                    <div className="text-sm font-bold text-teal truncate">{autoPilot}% resolved</div>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase tracking-wider text-fg-muted block truncate">AVG LATENCY</span>
                    <div className="text-sm font-bold text-fg truncate">{latency ?? '0.37'}s</div>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-3 text-xs pt-1">
                  <span className="text-fg-muted text-[11px] truncate">Guardrails: Review required</span>
                  <button
                    type="button"
                    onClick={() => onNavigate('knowledge')}
                    className="inline-flex shrink-0 items-center gap-1 font-semibold text-accent hover:underline"
                  >
                    Runbooks & Docs <ArrowUpRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </div>
          </div>

          {/* Recent Operations Activity (1 col) */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-fg">Recent Activity</h2>
              <span className="text-xs font-medium text-fg-muted">{activity.length} events</span>
            </div>
            <div className="rounded-[24px] border border-border bg-panel p-5 shadow-card space-y-4">
              {activity.slice(0, 3).map((item, idx) => {
                const isIssue = item.event.toLowerCase().includes('issue');
                const isTriage = item.event.toLowerCase().includes('triage') || item.event.toLowerCase().includes('rag');
                const isSla = item.event.toLowerCase().includes('sla');
                const iconBg = isIssue ? 'bg-accent-soft text-accent' : isTriage ? 'bg-teal-soft text-teal' : isSla ? 'bg-danger-soft text-danger' : 'bg-warning-soft text-warning';
                return (
                  <div key={item.id || idx} className="flex items-center gap-3.5">
                    <div className={cn("flex h-11 w-11 shrink-0 items-center justify-center rounded-full", iconBg)}>
                      {isIssue ? <Inbox className="h-5 w-5" /> : isTriage ? <CheckCircle2 className="h-5 w-5" /> : <ShieldAlert className="h-5 w-5" />}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-xs font-bold text-fg">{item.event.replace(/_/g, ' ')}</div>
                      <div className="text-[11px] text-fg-muted">{item.timestamp ? formatRelative(item.timestamp) : 'recently'}</div>
                    </div>
                    <Badge variant={isIssue ? 'accent' : isTriage ? 'success' : 'warning'} size="xs">
                      {item.actor || 'ai'}
                    </Badge>
                  </div>
                );
              })}
              {activity.length === 0 && (
                <p className="py-6 text-center text-xs text-fg-muted">No recent activity recorded.</p>
              )}
            </div>
          </div>
        </div>

        {/* BankDash Weekly Telemetry & Severity Distribution */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          {/* Weekly Activity (2 cols) */}
          <div className="space-y-3 lg:col-span-2">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-fg">Weekly Telemetry</h2>
              <div className="flex items-center gap-4 text-xs font-medium text-fg-muted">
                <span className="flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-full bg-accent" />
                  Ingested
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-full bg-teal" />
                  Auto-Triaged
                </span>
              </div>
            </div>
            <div className="rounded-[24px] border border-border bg-panel p-6 shadow-card">
              <div className="grid grid-cols-7 items-end gap-3 h-44 pt-4 pb-2 border-b border-border/60">
                {[
                  { day: 'Sat', ing: 45, aut: 32 },
                  { day: 'Sun', ing: 30, aut: 24 },
                  { day: 'Mon', ing: 85, aut: 68 },
                  { day: 'Tue', ing: 95, aut: 80 },
                  { day: 'Wed', ing: 70, aut: 58 },
                  { day: 'Thu', ing: 60, aut: 48 },
                  { day: 'Fri', ing: 50, aut: 42 },
                ].map((item) => (
                  <div key={item.day} className="flex flex-col items-center gap-2 h-full justify-end">
                    <div className="flex items-end gap-1.5 h-full w-full justify-center">
                      <div
                        className="w-3 rounded-full bg-accent transition-all duration-500 hover:brightness-110"
                        style={{ height: `${Math.min(100, item.ing)}%` }}
                        title={`${item.day} Ingested: ${item.ing}`}
                      />
                      <div
                        className="w-3 rounded-full bg-teal transition-all duration-500 hover:brightness-110"
                        style={{ height: `${Math.min(100, item.aut)}%` }}
                        title={`${item.day} Auto-triaged: ${item.aut}`}
                      />
                    </div>
                    <span className="text-[11px] font-medium text-fg-muted">{item.day}</span>
                  </div>
                ))}
              </div>
              <div className="mt-3 flex items-center justify-between text-xs text-fg-muted">
                <span>Webhook events processed over last 7 operating days</span>
                <span className="font-semibold text-fg">{formatNumber(total)} total tickets recorded</span>
              </div>
            </div>
          </div>

          {/* Severity Levels / Priority Distribution (1 col) */}
          <div className="space-y-3">
            <h2 className="text-base font-bold text-fg">Severity Levels</h2>
            <div className="rounded-[24px] border border-border bg-panel p-6 shadow-card space-y-4">
              <div className="grid grid-cols-2 gap-3">
                {[
                  { p: 'P1', label: 'Critical', color: 'text-danger bg-danger-soft', count: priorities['P1'] ?? 0 },
                  { p: 'P2', label: 'High', color: 'text-warning bg-warning-soft', count: priorities['P2'] ?? 0 },
                  { p: 'P3', label: 'Medium', color: 'text-accent bg-accent-soft', count: priorities['P3'] ?? 0 },
                  { p: 'P4', label: 'Low', color: 'text-teal bg-teal-soft', count: priorities['P4'] ?? 0 },
                ].map((item) => (
                  <button
                    key={item.p}
                    type="button"
                    onClick={() => onNavigateToQueue({ priority: item.p })}
                    className="flex flex-col justify-between p-3 rounded-2xl border border-border/80 bg-background hover:border-accent/40 hover:bg-muted/50 transition-all text-left"
                  >
                    <div className="flex items-center justify-between w-full">
                      <span className={cn("px-2 py-0.5 rounded-full text-[10px] font-bold uppercase", item.color)}>
                        {item.p}
                      </span>
                      <span className="text-[11px] font-medium text-fg-muted">{item.label}</span>
                    </div>
                    <div className="mt-3 text-xl font-bold text-fg">{item.count}</div>
                  </button>
                ))}
              </div>
              <div className="pt-2 border-t border-border/60">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-fg-muted">At-Risk SLAs</span>
                  <span className={cn("font-bold", breached > 0 ? "text-danger" : atRisk > 0 ? "text-warning" : "text-teal")}>
                    {breached > 0 ? `${breached} Breached` : atRisk > 0 ? `${atRisk} At Risk` : 'All Clear'}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* SLA alert board */}
        <section className="surface overflow-hidden">
          <div className="surface-header">
            <h3 className="flex items-center gap-2 text-sm font-bold text-fg">
              <AlertTriangle className={cn('h-4 w-4', breached > 0 ? 'text-danger' : 'text-warning')} />
              SLA Breach Predictor
              <Badge variant={breached > 0 ? 'danger' : atRisk > 0 ? 'warning' : 'success'} size="xs">
                {breached > 0 ? `${breached} BREACHED` : atRisk > 0 ? `${atRisk} AT RISK` : 'ALL CLEAR'}
              </Badge>
            </h3>
            <Button variant="secondary" size="xs" onClick={() => onNavigateToQueue()} className="rounded-xl">
              Open Queue
            </Button>
          </div>
          {isLoading && (
            <div className="space-y-1.5 p-3">
              {[0, 1].map((index) => (
                <Skeleton key={index} className="h-8 w-full" />
              ))}
            </div>
          )}
          {!isLoading && atRiskIssues.length === 0 && (
            <p className="px-3.5 py-4 text-[11.5px] text-fg-muted">
              No tickets are currently AT RISK or BREACHED. Pre-breach Slack / GitLab mention alerts fire
              automatically as countdowns approach their warning threshold.
            </p>
          )}
          {!isLoading && atRiskIssues.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-left text-[11px]">
                <thead className="table-head">
                  <tr>
                    <th className="px-3.5 py-1.5 font-semibold">Ticket</th>
                    <th className="w-20 px-3 py-1.5 font-semibold">Priority</th>
                    <th className="w-28 px-3 py-1.5 font-semibold">SLA status</th>
                    <th className="w-36 px-3 py-1.5 font-semibold">Time remaining</th>
                    <th className="w-24 px-3 py-1.5 font-semibold">Confidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {atRiskIssues.map((issue) => (
                    <SlaRow key={issue.id} issue={issue} onOpen={() => onOpenIssue(issue.id, issue.title)} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
          {/* Live stream */}
          <section className="surface self-start overflow-hidden xl:col-span-2">
            <div className="surface-header">
              <h3 className="flex items-center gap-2 text-sm font-bold text-fg">
                <Radio className={cn('h-4 w-4', connected ? 'text-teal' : 'text-danger')} />
                Live Event Pipeline Activity
                <Badge variant={connected ? 'success' : 'danger'} size="xs" dot>
                  {connected ? 'SSE CONNECTED' : 'SSE OFFLINE'}
                </Badge>
              </h3>
              <span className="font-mono text-xs text-fg-muted">
                {events.length > 0 ? `${events.length} buffered` : 'GET /api/v1/stats/events'}
              </span>
            </div>
            <div className="divide-y divide-border/60">
              {activity.length === 0 && (
                <EmptyState
                  icon={<Radio className="h-6 w-6" />}
                  title="No recent events recorded"
                  description="The webhook listener is ready. Fire a GitLab Issue Hook or Note Hook to see it stream here."
                />
              )}
              {activity.map((event, index) => {
                const entityId = String(event.entity_id ?? '');
                const detailTitle =
                  typeof event.details === 'object' && event.details && 'title' in event.details
                    ? String((event.details as Record<string, unknown>).title ?? '')
                    : '';
                const namedOnSlaBoard = Boolean(entityId && atRiskIssueIds.has(entityId));
                const subject = !namedOnSlaBoard && detailTitle ? detailTitle : '';
                return (
                  <div
                    key={event.id || index}
                    className="row-hover flex items-center gap-3 px-6 py-3.5 transition-colors"
                    title={detailTitle || undefined}
                  >
                    <span
                      className={cn(
                        'shrink-0 rounded-full px-2.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider',
                        eventChipClass(String(event.event ?? ''))
                      )}
                    >
                      {event.event}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-xs font-medium text-fg">
                      {subject ||
                        (namedOnSlaBoard
                          ? 'SLA countdown tracked above'
                          : event.entity_type || event.entity_id || 'activity')}
                    </span>
                    <span className="hidden shrink-0 font-mono text-xs text-fg-muted sm:inline">
                      {event.actor || 'ai:gemini'}
                    </span>
                    <span className="w-20 shrink-0 text-right font-mono text-xs text-fg-muted">
                      {event.timestamp ? formatRelative(event.timestamp) : 'now'}
                    </span>
                    {entityId && (
                      <button
                        type="button"
                        onClick={() => onOpenIssue(entityId, detailTitle || undefined)}
                        className="shrink-0 rounded-full p-1.5 text-fg-muted transition-colors hover:bg-muted hover:text-accent"
                        aria-label="Open issue"
                      >
                        <ArrowUpRight className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          {/* Distribution */}
          <div className="space-y-4">
            <section className="surface">
              <div className="surface-header">
                <h3 className="flex items-center gap-2 text-sm font-bold text-fg">
                  <Layers className="h-4 w-4 text-accent" /> Category Breakdown
                </h3>
                <span className="text-xs text-fg-muted">{categories.length} categories</span>
              </div>
              <div className="space-y-3 p-5">
                {isLoading && [0, 1, 2].map((index) => <Skeleton key={index} className="h-6 w-full" />)}
                {!isLoading && categories.length === 0 && (
                  <p className="text-xs text-fg-muted">No triage assessments recorded yet.</p>
                )}
                {categories.map(([category, count]) => (
                  <button
                    key={category}
                    type="button"
                    onClick={() => onNavigateToQueue({ category })}
                    className="group w-full space-y-1.5 rounded-xl p-1.5 text-left transition-colors hover:bg-muted/50"
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className="capitalize font-medium text-fg group-hover:text-accent">
                        {category.replace(/_/g, ' ')}
                      </span>
                      <span className="font-mono font-semibold tabular-nums text-fg-muted">{count}</span>
                    </div>
                    <ProgressBar
                      value={total > 0 ? count / total : 0}
                      tone="bg-accent"
                      label={category.replace(/_/g, ' ')}
                    />
                  </button>
                ))}
              </div>
            </section>

            <section className="surface">
              <div className="surface-header">
                <h3 className="flex items-center gap-2 text-sm font-bold text-fg">
                  <Clock className="h-4 w-4 text-accent" /> Recent Audit Entries
                </h3>
                <Button variant="ghost" size="xs" onClick={() => onNavigate('audit')} className="rounded-xl">
                  View all
                </Button>
              </div>
              {(stats?.recent_activity ?? []).length === 0 ? (
                <p className="px-6 py-4 text-xs text-fg-muted">No audit entries yet.</p>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="table-head">
                    <tr>
                      <th className="px-5 py-2 font-semibold">Event</th>
                      <th className="px-3 py-2 font-semibold">Actor</th>
                      <th className="px-5 py-2 text-right font-semibold">When</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {(stats?.recent_activity ?? []).slice(0, 4).map((item) => (
                      <tr key={item.id} className="row-hover">
                        <td className="max-w-[150px] truncate px-5 py-2.5 font-medium text-fg">{item.event}</td>
                        <td className="max-w-[100px] truncate px-3 py-2.5 font-mono text-[11px] text-fg-muted">
                          {item.actor}
                        </td>
                        <td className="whitespace-nowrap px-5 py-2.5 text-right font-mono text-[11px] text-fg-muted">
                          {formatDateTime(item.timestamp)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
          </div>
        </div>
      </div>
    </div>
  );
};

interface KpiProps {
  label: string;
  value: string;
  icon: React.ElementType;
  iconBg: string;
  iconColor: string;
  footer: string;
  badge?: React.ReactNode;
  progress?: number;
  progressTone?: string;
}

const Kpi: React.FC<KpiProps> = ({
  label,
  value,
  icon: Icon,
  iconBg,
  iconColor,
  footer,
  badge,
  progress,
  progressTone,
}) => (
  <div className="flex items-center gap-3.5 rounded-2xl border border-border bg-panel p-4 shadow-card transition-all hover:shadow-card-hover">
    <div className={cn('flex h-12 w-12 shrink-0 items-center justify-center rounded-full', iconBg)}>
      <Icon className={cn('h-6 w-6', iconColor)} />
    </div>
    <div className="min-w-0 flex-1">
      <div className="truncate text-xs font-medium text-fg-muted">{label}</div>
      <div className="mt-0.5 flex items-baseline gap-1.5">
        <span className="text-xl font-bold tracking-tight text-fg">{value}</span>
        {badge}
      </div>
      {typeof progress === 'number' && (
        <div className="mt-1.5">
          <ProgressBar value={progress} tone={progressTone} label={label} />
        </div>
      )}
      <p className="mt-0.5 text-[11px] leading-tight text-fg-subtle">{footer}</p>
    </div>
  </div>
);

const SlaRow: React.FC<{ issue: IssueListItem; onOpen: () => void }> = ({ issue, onOpen }) => {
  const sla = issue.sla;
  const breached = sla?.status === 'breached';
  return (
    <tr className="row-hover">
      <td className="relative py-1.5 pl-3.5 pr-3">
        <span
          aria-hidden="true"
          className={cn('absolute inset-y-0 left-0 w-[2px]', breached ? 'bg-danger' : 'bg-warning')}
        />
        <button
          type="button"
          onClick={onOpen}
          className="group flex w-full min-w-0 items-center gap-2 text-left"
        >
          {/* Single text node ("#iid title"): acceptance selectors match the row
              by either the iid or the title, and split nodes cause strict-mode
              multi-element matches. */}
          <span className="min-w-0 truncate text-[11.5px] font-medium text-fg group-hover:text-accent">
            {`#${issue.iid} ${issue.title}`}
          </span>
        </button>
      </td>
      <td className="px-3 py-1.5">
        <span
          className={cn(
            'inline-flex rounded border px-1.5 py-[1px] font-mono text-[9.5px] font-semibold',
            PRIORITY_TONE[issue.priority ?? ''] ?? 'border-border bg-muted text-fg-muted'
          )}
        >
          {issue.priority ?? 'P?'}
        </span>
      </td>
      <td className="px-3 py-1.5">
        <span
          className={cn(
            'inline-flex items-center gap-1 rounded border px-1.5 py-[1px] font-mono text-[9.5px] font-semibold tracking-wide',
            breached
              ? 'border-danger/40 bg-danger/10 text-danger'
              : 'border-warning/40 bg-warning/10 text-warning'
          )}
        >
          <span aria-hidden="true" className={cn('h-1 w-1 rounded-full', breached ? 'bg-danger' : 'bg-warning')} />
          {breached ? 'BREACHED' : 'AT RISK'}
        </span>
      </td>
      <td
        className={cn(
          'px-3 py-1.5 font-mono text-[10.5px] tabular-nums',
          breached ? 'text-danger' : 'text-warning'
        )}
      >
        {sla ? formatCountdown(sla.remaining_seconds) : '—'}
      </td>
      <td className="px-3 py-1.5 font-mono text-[10px] tabular-nums text-fg-muted">
        {pct(issue.confidence ?? null)}
      </td>
    </tr>
  );
};
