import React from 'react';
import { AlertCircle, CheckCircle, ChevronRight, Clock, Inbox, Search, Sparkles, Timer } from 'lucide-react';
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
  const [searchQuery, setSearchQuery] = React.useState('');

  const displayIssues = React.useMemo(() => {
    if (!searchQuery.trim()) return issues;
    const q = searchQuery.toLowerCase().trim();
    return issues.filter(
      (issue) =>
        issue.title.toLowerCase().includes(q) ||
        String(issue.iid).includes(q) ||
        issue.author_username.toLowerCase().includes(q) ||
        (issue.component || '').toLowerCase().includes(q)
    );
  }, [issues, searchQuery]);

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
    <div className="flex h-full flex-col bg-white rounded-2xl shadow-[0_4px_24px_rgba(223,230,242,0.65)] border border-[#E6EFF5] overflow-hidden">
      <div className="border-b border-[#E6EFF5] bg-white p-4">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="grid h-8 w-8 place-items-center rounded-xl bg-[#E8EEFF] text-[#2D60FF]">
              <Inbox className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-[#343C6A]">Triage Queue</h2>
            </div>
            <span className="rounded-full bg-[#E8EEFF] px-2.5 py-0.5 font-mono text-[11px] font-bold text-[#2D60FF]">
              {issues.length}
            </span>
          </div>
          <div className="flex items-center gap-1.5 text-[10px] text-[#718EBF]">
            <span className="font-medium">Navigate</span>
            <Kbd>J</Kbd>
            <Kbd>K</Kbd>
            {isFetching && <span className="ml-1 h-2 w-2 animate-pulse rounded-full bg-[#2D60FF]" />}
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
                  'rounded-full px-3 py-1 text-[11px] font-semibold transition-all duration-150',
                  active
                    ? 'bg-[#2D60FF] text-white shadow-sm shadow-blue-500/25'
                    : 'bg-[#F5F7FA] text-[#718EBF] hover:bg-[#E8EEFF] hover:text-[#2D60FF]'
                )}
              >
                {FILTER_LABELS[status] ?? status}
              </button>
            );
          })}
        </div>

        {/* Real-time search filter */}
        <div className="relative mt-3">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#718EBF]" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filter queue by title, #iid, author..."
            className="w-full rounded-xl border border-[#E6EFF5] bg-[#F5F7FA] pl-8 pr-7 py-1.5 text-xs text-[#343C6A] placeholder:text-[#718EBF]/60 focus:border-[#2D60FF] focus:bg-white focus:outline-none transition-all"
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => setSearchQuery('')}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs font-bold text-[#718EBF] hover:text-[#343C6A]"
              title="Clear search"
            >
              ×
            </button>
          )}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto bg-[#F5F7FA]/40 p-2.5">
        {isLoading && (
          <div className="space-y-2 p-1">
            {[0, 1, 2, 3].map((index) => (
              <Skeleton key={index} className="h-20 w-full rounded-xl" />
            ))}
          </div>
        )}

        {!isLoading && (displayIssues.length === 0 || issues.length === 0) && (
          <div className="p-6">
            <EmptyState
              icon={<Inbox className="h-8 w-8 text-[#718EBF]" />}
              title="No issues match this filter"
              description="New GitLab Issue Hooks and reconciled tickets appear here automatically."
            />
          </div>
        )}

        {!isLoading && displayIssues.length > 0 && (
          <ul className="space-y-2">
            {displayIssues.map((issue) => {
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
                      'group relative flex w-full flex-col gap-2 rounded-xl p-3 text-left transition-all duration-150 border',
                      selected
                        ? 'bg-[#F4F7FE] border-[#2D60FF] shadow-sm ring-1 ring-[#2D60FF]/20'
                        : isDuplicateCandidate
                          ? 'bg-rose-50/50 border-rose-200/80 hover:bg-rose-50'
                          : 'bg-white border-[#E6EFF5] hover:bg-[#F8FAFC] hover:border-[#CCDCE8] hover:shadow-sm'
                    )}
                  >
                    <div className="flex items-center gap-1.5">
                      {isDuplicateCandidate ? (
                        <span className="rounded-full bg-rose-100/70 px-2 py-0.5 font-mono text-[10px] font-bold text-rose-600">
                          dup of #{anchorIid}
                        </span>
                      ) : (
                        <span
                          className={cn(
                            'font-mono text-[11px] font-bold tabular-nums',
                            selected ? 'text-[#2D60FF]' : 'text-[#718EBF]'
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
                          'ml-auto h-3.5 w-3.5 transition-transform duration-150',
                          selected ? 'text-[#2D60FF] translate-x-0.5' : 'text-[#718EBF] group-hover:translate-x-1'
                        )}
                      />
                    </div>

                    <div className="line-clamp-2 text-[12.5px] font-semibold leading-snug text-[#343C6A]">
                      {issue.title}
                    </div>

                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10.5px] text-[#718EBF]">
                      <span className="truncate font-medium">@{issue.author_username}</span>
                      <span aria-hidden="true" className="text-slate-300">·</span>
                      <span className="tabular-nums">{formatRelative(issue.created_at)}</span>
                      {typeof issue.confidence === 'number' && (
                        <span
                          className={cn(
                            'flex items-center gap-0.5 font-mono font-semibold tabular-nums',
                            issue.confidence >= 0.85
                              ? 'text-emerald-600'
                              : issue.confidence >= 0.65
                                ? 'text-amber-600'
                                : 'text-rose-600'
                          )}
                        >
                          <Sparkles className="h-2.5 w-2.5" />
                          {pct(issue.confidence)}
                        </span>
                      )}
                      {issue.component && (
                        <span className="truncate rounded-md bg-[#F5F7FA] px-1.5 py-0.5 font-mono text-[9.5px] font-medium text-[#718EBF]">
                          {issue.component}
                        </span>
                      )}
                      {sla && (
                        <span
                          className={cn(
                            'ml-auto flex items-center gap-1 font-mono text-[10px] font-semibold tabular-nums',
                            sla.status === 'breached'
                              ? 'text-rose-600'
                              : sla.status === 'at_risk'
                                ? 'text-amber-600'
                                : 'text-[#718EBF]'
                          )}
                        >
                          <Timer className="h-3 w-3" />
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

      <div className="border-t border-[#E6EFF5] bg-[#FAFCFE] px-4 py-2.5 text-[11px] text-[#718EBF] flex items-center justify-between">
        <span className="font-medium">
          <strong className="text-[#343C6A] font-bold tabular-nums">{issues.length}</strong> issues in queue
        </span>
        <span className="text-[10px] font-mono text-[#718EBF]">SLA: P1 15m · P2 1h · P3 8h · P4 24h</span>
      </div>
    </div>
  );
};
