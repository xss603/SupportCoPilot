import React from 'react';
import { AlertCircle, CheckCircle, ChevronRight, Clock, Inbox, Sparkles, Timer } from 'lucide-react';
import { cn, formatCountdown, formatRelative, pct, priorityTone, statusTone } from '../lib/utils';
import { Badge, EmptyState, Kbd, Skeleton } from './ui';
import type { IssueListItem } from '../types';

interface TriageQueueProps {
  issues: IssueListItem[];
  /** Candidate iid -> anchor iid for confirmed semantic duplicates. */
  duplicateAnchors?: Record<number, number>;
  selectedIssueId?: string;
  onSelectIssue: (issue: IssueListItem) => void;
  statusFilter: string;
  statuses: string[];
  onStatusFilterChange: (status: string) => void;
  isLoading: boolean;
  isFetching: boolean;
  onStep: (delta: number) => void;
}

const FILTER_LABELS: Record<string, string> = {
  '': 'All Issues',
  pending_approval: 'Pending Approval',
  triaged: 'Triaged',
  auto_resolved: 'Auto-Resolved',
  human_review: 'Human Review',
  closed: 'Closed',
};

const STATUS_ICONS: Record<string, React.ElementType> = {
  auto_resolved: CheckCircle,
  pending_approval: Clock,
  human_review: AlertCircle,
  triaged: Sparkles,
};

export const TriageQueue: React.FC<TriageQueueProps> = ({
  issues,
  duplicateAnchors,
  selectedIssueId,
  onSelectIssue,
  statusFilter,
  statuses,
  onStatusFilterChange,
  isLoading,
  isFetching,
  onStep,
}) => {
  // J / K queue navigation. Guarded so typing in inputs, textareas, selects or
  // contentEditable surfaces never moves the selection out from under the user.
  React.useEffect(() => {
    const isTypingTarget = (target: EventTarget | null): boolean => {
      const element = target as HTMLElement | null;
      if (!element) return false;
      return (
        element.tagName === 'INPUT' ||
        element.tagName === 'TEXTAREA' ||
        element.tagName === 'SELECT' ||
        element.isContentEditable
      );
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (isTypingTarget(event.target)) return;
      // Never move the queue selection while a modal is in front of it.
      if (document.querySelector('[role="dialog"]')) return;
      const key = event.key.toLowerCase();
      if (key === 'j') {
        event.preventDefault();
        onStep(1);
      } else if (key === 'k') {
        event.preventDefault();
        onStep(-1);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onStep]);

  return (
    <div className="flex h-full flex-col border-r border-border bg-background/40">
      <div className="border-b border-border bg-panel/60 p-3">
        <div className="mb-2.5 flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <Inbox className="h-3.5 w-3.5 text-accent" />
            <span className="section-label">Triage Queue</span>
            <span className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[9.5px] tabular-nums text-fg-muted">
              {issues.length}
            </span>
          </div>
          <div className="flex items-center gap-1 text-[9.5px] text-fg-subtle">
            <Kbd>J</Kbd>
            <Kbd>K</Kbd>
            {isFetching && <span className="ml-1 h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />}
          </div>
        </div>

        <div aria-label="Issue status filter" className="flex flex-wrap gap-1.5">
          {statuses.map((status) => {
            const active = statusFilter === status;
            return (
              <button
                key={status || 'all'}
                type="button"
                aria-pressed={active}
                onClick={() => onStatusFilterChange(status)}
                className={cn(
                  'rounded-full px-3 py-1 text-[11px] font-semibold transition-all',
                  active
                    ? 'bg-accent text-white shadow-sm'
                    : 'bg-muted/60 text-fg-muted hover:bg-muted hover:text-fg'
                )}
              >
                {FILTER_LABELS[status] ?? status}
              </button>
            );
          })}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {isLoading && (
          <div className="space-y-2 p-2.5">
            {[0, 1, 2, 3].map((index) => (
              <Skeleton key={index} className="h-16 w-full" />
            ))}
          </div>
        )}

        {!isLoading && issues.length === 0 && (
          <EmptyState
            icon={<Inbox className="h-6 w-6" />}
            title="No issues match this filter"
            description="New GitLab Issue Hooks and reconciled tickets appear here automatically."
          />
        )}

        {!isLoading && issues.length > 0 && (
          <ul className="divide-y divide-border/60">
            {issues.map((issue) => {
              const selected = issue.id === selectedIssueId;
              const anchorIid = duplicateAnchors?.[issue.iid];
              const isDuplicateCandidate = anchorIid !== undefined;
              const StatusIcon = STATUS_ICONS[issue.status] ?? Sparkles;
              const sla = issue.sla;
              return (
                <li key={issue.id}>
                  <button
                    type="button"
                    onClick={() => onSelectIssue(issue)}
                    onDoubleClick={() => onStep(1)}
                    aria-current={selected ? 'true' : undefined}
                    className={cn(
                      'group relative flex w-full flex-col gap-1.5 border-l-2 px-3 py-2.5 text-left transition-colors',
                      selected
                        ? 'border-l-accent bg-accent/[0.08]'
                        : isDuplicateCandidate
                          ? 'border-l-pink/45 opacity-80 hover:bg-muted/50 hover:opacity-100'
                          : 'border-l-transparent hover:bg-muted/50'
                    )}
                  >
                    <div className="flex items-center gap-1.5">
                      {isDuplicateCandidate ? (
                        <span className="rounded border border-pink/35 bg-pink/10 px-1.5 py-[1px] font-mono text-[9.5px] font-semibold text-pink">
                          dup of #{anchorIid}
                        </span>
                      ) : (
                        <span
                          className={cn(
                            'font-mono text-[10px] font-semibold tabular-nums',
                            selected ? 'text-accent' : 'text-fg-subtle'
                          )}
                        >
                          #{issue.iid}
                        </span>
                      )}
                      {issue.priority && (
                        <Badge variant={priorityTone(issue.priority)} size="xs" className="font-mono">
                          {issue.priority}
                        </Badge>
                      )}
                      <Badge variant={statusTone(issue.status)} size="xs">
                        <StatusIcon className="h-2.5 w-2.5" />
                        {issue.status.replace(/_/g, ' ')}
                      </Badge>
                      {issue.abstained && <Badge variant="danger" size="xs">abstained</Badge>}
                      <ChevronRight
                        className={cn(
                          'ml-auto h-3 w-3 transition-transform',
                          selected ? 'text-accent' : 'text-fg-subtle group-hover:translate-x-0.5'
                        )}
                      />
                    </div>

                    <div className="line-clamp-2 text-[12px] font-medium leading-snug text-fg">{issue.title}</div>

                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px] text-fg-subtle">
                      <span className="truncate">@{issue.author_username}</span>
                      <span aria-hidden="true" className="text-border-strong">·</span>
                      <span className="tabular-nums">{formatRelative(issue.created_at)}</span>
                      {typeof issue.confidence === 'number' && (
                        <span
                          className={cn(
                            'flex items-center gap-0.5 font-mono tabular-nums',
                            issue.confidence >= 0.85
                              ? 'text-success'
                              : issue.confidence >= 0.65
                                ? 'text-warning'
                                : 'text-danger'
                          )}
                        >
                          <Sparkles className="h-2.5 w-2.5" />
                          {pct(issue.confidence)}
                        </span>
                      )}
                      {issue.component && (
                        <span className="truncate rounded border border-border/70 bg-muted px-1 py-0.5 font-mono text-[9.5px] text-fg-muted">
                          {issue.component}
                        </span>
                      )}
                      {sla && (
                        <span
                          className={cn(
                            'ml-auto flex items-center gap-1 font-mono text-[9.5px] tabular-nums',
                            sla.status === 'breached'
                              ? 'text-danger'
                              : sla.status === 'at_risk'
                                ? 'text-warning'
                                : 'text-fg-subtle'
                          )}
                        >
                          <Timer className="h-2.5 w-2.5" />
                          {sla.status === 'ok' ? formatCountdown(sla.remaining_seconds) : sla.status.toUpperCase()}
                        </span>
                      )}
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div className="border-t border-border bg-panel/60 px-3 py-2 text-[9.5px] text-fg-subtle">
        <span className="font-mono tabular-nums text-fg-muted">{issues.length}</span> issues · SLA target P1 15m / P2
        60m / P3 8h / P4 24h
      </div>
    </div>
  );
};
