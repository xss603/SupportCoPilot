import React from 'react';
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronUp,
  Code,
  Copy,
  ExternalLink,
  Eye,
  FileCode2,
  GitBranch,
  GitCompare,
  History,
  Info,
  Pencil,
  RotateCw,
  ShieldCheck,
  Sparkles,
  Tag,
  Terminal,
  Timer,
  Trash2,
  X,
} from 'lucide-react';
import {
  actionTone,
  cn,
  confidenceTone,
  copyText,
  formatCountdown,
  formatRelative,
  initials,
  pct,
  priorityTone,
  slaTone,
  statusTone,
} from '../lib/utils';
import { SafeMarkdown } from '../lib/markdown';
import {
  Badge,
  Button,
  Dialog,
  EmptyState,
  ErrorState,
  Kbd,
  ProgressBar,
  SectionLabel,
  Skeleton,
  Tabs,
} from './ui';
import type { ApproveDecision, DiagnosticRunbook, IssueDetail, ProposedAction } from '../types';

interface SplitPaneWorkbenchProps {
  issue?: IssueDetail;
  isLoading: boolean;
  isError: boolean;
  onRetryDetail: () => void;
  onApprove: (issueId: string, decision: ApproveDecision) => Promise<void>;
  onReject: (issue: IssueDetail) => void;
  onOpenCloneModal: (issue: IssueDetail) => void;
  onReTriage: (issueId: string) => void;
  onRetryAction: (actionId: string) => void;
  approving: boolean;
  actionBusyId: string | null;
}

const isOpenAction = (action: ProposedAction): boolean => {
  const status = (action.status || '').toUpperCase();
  return status === 'DRAFT' || status === 'APPROVED';
};

/** Confidence / retrieval-score chip palette (teal above threshold, amber below). */
const scoreChipClass = (score: number): string =>
  score >= 0.65 ? 'border-teal/40 bg-teal/10 text-teal' : 'border-warning/40 bg-warning/10 text-warning';

const confidenceBarTone = (confidence: number | null): string => {
  const tone = confidenceTone(confidence);
  if (tone === 'success') return 'bg-teal';
  if (tone === 'warning') return 'bg-warning';
  return 'bg-danger';
};

export const SplitPaneWorkbench: React.FC<SplitPaneWorkbenchProps> = ({
  issue,
  isLoading,
  isError,
  onRetryDetail,
  onApprove,
  onReject,
  onOpenCloneModal,
  onReTriage,
  onRetryAction,
  approving,
  actionBusyId,
}) => {
  const composerRef = React.useRef<HTMLTextAreaElement>(null);
  const [draftReply, setDraftReply] = React.useState('');
  const [originalReply, setOriginalReply] = React.useState('');
  const [selectedActions, setSelectedActions] = React.useState<Set<string>>(new Set());
  const [labels, setLabels] = React.useState<string[]>([]);
  const [tab, setTab] = React.useState('diagnosis');
  const [composerMode, setComposerMode] = React.useState<'edit' | 'diff' | 'preview'>('edit');
  const [descExpanded, setDescExpanded] = React.useState(true);
  const [isCommentModalOpen, setIsCommentModalOpen] = React.useState(false);
  const [showConfidenceBreakdown, setShowConfidenceBreakdown] = React.useState(false);
  const [copied, setCopied] = React.useState<string | null>(null);
  const [submitting, setSubmitting] = React.useState(false);

  // Backward-compatible preview getter & setter for contract tests
  const preview = composerMode === 'preview';
  const setPreview = React.useCallback((val: boolean | ((prev: boolean) => boolean)) => {
    setComposerMode((curr) => {
      const nextBool = typeof val === 'function' ? val(curr === 'preview') : val;
      return nextBool ? 'preview' : 'edit';
    });
  }, []);

  const insertFormatting = (prefix: string, suffix: string) => {
    if (!composerRef.current) return;
    const start = composerRef.current.selectionStart;
    const end = composerRef.current.selectionEnd;
    const selected = draftReply.substring(start, end) || 'text';
    const next = draftReply.substring(0, start) + prefix + selected + suffix + draftReply.substring(end);
    setDraftReply(next);
    setTimeout(() => {
      composerRef.current?.focus();
      composerRef.current?.setSelectionRange(start + prefix.length, start + prefix.length + selected.length);
    }, 0);
  };

  const actions = React.useMemo<ProposedAction[]>(() => {
    if (!issue) return [];
    if (issue.proposed_actions?.length) return issue.proposed_actions;
    return issue.triage?.proposed_actions ?? [];
  }, [issue]);

  // Reset tab/preview when switching to a different issue.
  React.useEffect(() => {
    if (!issue) return;
    setTab('diagnosis');
    setComposerMode('edit');
    setShowConfidenceBreakdown(false);
  }, [issue?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Sync local editor state whenever the selected issue or its triage assessment updates (e.g. after Re-triage).
  React.useEffect(() => {
    if (!issue) return;
    const reply = issue.triage?.draft_reply_markdown ?? '';
    setDraftReply(reply);
    setOriginalReply(reply);
    setLabels(issue.triage?.suggested_labels ?? []);
    setSelectedActions(new Set(actions.filter(isOpenAction).map((action) => action.id)));
  }, [issue?.id, issue?.triage?.id, issue?.triage?.draft_reply_markdown]); // eslint-disable-line react-hooks/exhaustive-deps

  const triage = issue?.triage;
  const dirty = draftReply !== originalReply;

  const toggleAction = (id: string) => {
    setSelectedActions((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleLabel = (label: string) => {
    setLabels((current) =>
      current.includes(label) ? current.filter((item) => item !== label) : [...current, label]
    );
  };

  const runApprove = React.useCallback(async () => {
    if (!issue || submitting || approving) return;
    const open = actions.filter(isOpenAction);
    if (open.length > 0 && selectedActions.size === 0) return;
    setSubmitting(true);
    try {
      await onApprove(issue.id, {
        action_ids: open.length > 0 ? Array.from(selectedActions) : undefined,
        edited_reply: draftReply,
        custom_labels: labels,
      });
      setOriginalReply(draftReply);
    } catch {
      /* toast surfaced by the mutation */
    } finally {
      setSubmitting(false);
    }
  }, [issue, submitting, approving, actions, selectedActions, draftReply, labels, onApprove]);

  const approveRef = React.useRef(runApprove);
  approveRef.current = runApprove;

  const issueRef = React.useRef(issue);
  issueRef.current = issue;
  const openCloneRef = React.useRef(onOpenCloneModal);
  openCloneRef.current = onOpenCloneModal;

  // Workbench shortcuts: A approve, C clone/escalate, E focus the reply editor.
  // Guarded so they never fire while the user is typing in a form control.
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
    const focusComposer = () => {
      const composer = composerRef.current;
      if (!composer) return;
      composer.focus();
      composer.setSelectionRange(composer.value.length, composer.value.length);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (isTypingTarget(event.target)) return;
      // Never fire an action shortcut while a modal dialog is in front.
      if (document.querySelector('[role="dialog"]')) return;
      if (event.key.toLowerCase() === 'a') {
        event.preventDefault();
        void approveRef.current();
      } else if (event.key.toLowerCase() === 'c') {
        const current = issueRef.current;
        if (!current) return;
        event.preventDefault();
        openCloneRef.current(current);
      } else if (event.key.toLowerCase() === 'e') {
        event.preventDefault();
        setIsCommentModalOpen(true);
        setTimeout(focusComposer, 60);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const copyCommand = async (command: string) => {
    await copyText(command);
    setCopied(command);
    window.setTimeout(() => setCopied(null), 1600);
  };

  if (isLoading) {
    return (
      <div className="flex-1 space-y-3 p-5">
        <Skeleton className="h-10 w-full" />
        <div className="grid grid-cols-2 gap-4">
          <Skeleton className="h-72 w-full" />
          <Skeleton className="h-72 w-full" />
        </div>
      </div>
    );
  }

  if (isError) {
    return (
      <div className="flex-1">
        <ErrorState
          title="Could not load this issue"
          message="GET /api/v1/issues/{id} failed. Check the API and retry."
          onRetry={onRetryDetail}
        />
      </div>
    );
  }

  if (!issue) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center bg-white rounded-2xl border border-[#E6EFF5] shadow-[0_4px_24px_rgba(223,230,242,0.65)]">
        <div className="grid h-14 w-14 place-items-center rounded-2xl bg-[#E8EEFF] text-[#2D60FF]">
          <Sparkles className="h-7 w-7" />
        </div>
        <div>
          <p className="text-sm font-bold text-[#343C6A]">Select an issue from the Triage Queue</p>
          <p className="mt-1 max-w-sm text-xs text-[#718EBF] leading-relaxed">
            Navigate with <Kbd>J</Kbd> and <Kbd>K</Kbd> to inspect the AI resolution, cited docs and approval-gated
            actions.
          </p>
        </div>
      </div>
    );
  }

  const sla = issue.sla;
  const confidence = triage?.confidence ?? null;
  const openActions = actions.filter(isOpenAction);
  const failedActions = actions.filter(
    (action) => (action.status || '').toUpperCase() === 'FAILED'
  );
  const selectedDestructive = openActions.some(
    (action) => action.is_destructive && selectedActions.has(action.id)
  );

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col bg-white rounded-2xl shadow-[0_4px_24px_rgba(223,230,242,0.65)] border border-[#E6EFF5] overflow-hidden">
      {/* Issue header / meta strip */}
      <div className="shrink-0 border-b border-[#E6EFF5] bg-white">
        <div className="flex items-center justify-between gap-3 px-5 pt-3.5">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="shrink-0 rounded-xl bg-[#E8EEFF] px-2.5 py-1 font-mono text-xs font-bold tabular-nums text-[#2D60FF]">
              #{issue.iid}
            </span>
            <h2 className="truncate text-base font-bold tracking-tight text-[#343C6A]">{issue.title}</h2>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Button
              variant="ghost"
              size="xs"
              onClick={() => onReTriage(issue.id)}
              title="Re-run AI triage"
              className="rounded-xl border border-[#E6EFF5] bg-white text-[#343C6A] hover:bg-[#F5F7FA] text-xs font-semibold px-3 py-1.5 shadow-xs"
            >
              <RotateCw className="h-3 w-3" /> Re-triage
            </Button>
            <a
              href={issue.web_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-7 items-center gap-1.5 rounded-xl border border-[#E6EFF5] bg-white px-3 text-xs font-semibold text-[#343C6A] shadow-xs transition-colors hover:bg-[#F5F7FA]"
            >
              GitLab <ExternalLink className="h-3 w-3 text-[#718EBF]" />
            </a>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-5 pb-3 pt-2 text-[11px] text-[#718EBF]">
          {triage && (
            <>
              <Badge variant={priorityTone(triage.priority)} size="xs" className="font-mono font-bold">
                {triage.priority}
              </Badge>
              <Badge variant={statusTone(issue.status)} size="xs">
                {issue.status.replace(/_/g, ' ')}
              </Badge>
            </>
          )}
          {issue.redaction_applied && (
            <span className="rounded-full bg-[#E8EEFF] px-2 py-0.5 font-mono text-[10px] font-bold text-[#2D60FF]">
              masked
            </span>
          )}
          {sla && (
            <Badge variant={slaTone(sla.status)} size="xs" className="font-mono">
              <Timer className="h-2.5 w-2.5" />
              {sla.status === 'ok' ? formatCountdown(sla.remaining_seconds) : sla.status.toUpperCase()}
            </Badge>
          )}
          <span aria-hidden="true" className="hidden h-3 w-px bg-slate-200 sm:block" />
          <span className="font-medium text-[#718EBF]">project {issue.project_id}</span>
          <span aria-hidden="true" className="h-3 w-px bg-slate-200" />
          <span className="font-medium text-[#718EBF]">opened {formatRelative(issue.created_at)}</span>
          <span aria-hidden="true" className="h-3 w-px bg-slate-200" />
          <span className="font-medium text-[#718EBF]">
            {actions.length} proposed action{actions.length === 1 ? '' : 's'}
          </span>
        </div>
      </div>

      {failedActions.length > 0 && (
        <div className="shrink-0 border-b border-rose-200 bg-rose-50/70 px-5 py-2.5">
          <div className="flex items-center gap-1.5 text-xs font-bold text-rose-700">
            <AlertTriangle className="h-4 w-4" />
            {failedActions.length} GitLab action{failedActions.length === 1 ? '' : 's'} failed — retry to finish execution
          </div>
          <ul className="mt-2 space-y-1.5">
            {failedActions.map((action) => (
              <li key={action.id} className="flex items-center gap-2">
                <span className="font-mono text-xs font-semibold text-[#343C6A]">
                  {action.action_type.replace(/_/g, ' ')}
                </span>
                {action.execution_error && (
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-rose-600">
                    {action.execution_error}
                  </span>
                )}
                <Button
                  variant="secondary"
                  size="xs"
                  loading={actionBusyId === action.id}
                  onClick={() => onRetryAction(action.id)}
                  className="rounded-xl border border-rose-200 bg-white"
                >
                  <RotateCw className="h-3 w-3" /> Retry
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Body: Horizontal Issue Description on top, Solution Generation below */}
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-[#F5F7FA]">
        {/* Horizontal Issue Description & Context Header (Top) */}
        <div className="shrink-0 border-b border-[#E6EFF5] bg-white shadow-2xs">
          {/* Potential duplicate banner if present */}
          {issue.duplicates.length > 0 && (
            <div className="border-b border-[#FFCCD3] bg-[#FFF0F2] px-5 py-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-xs font-bold text-rose-700">
                  <AlertTriangle className="h-4 w-4" /> Potential Duplicate / Related Issues Detected
                </span>
                <span className="rounded-full bg-rose-200/70 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                  {issue.duplicates.length} match(es)
                </span>
              </div>
              <ul className="mt-2 flex flex-wrap gap-2">
                {issue.duplicates.map((duplicate) => (
                  <li
                    key={duplicate.id}
                    className="flex items-center gap-2 rounded-xl border border-rose-200/60 bg-white px-3 py-1.5 shadow-2xs"
                  >
                    <span className="font-mono text-xs font-bold tabular-nums text-rose-600">
                      #{duplicate.candidate_iid}
                    </span>
                    <a
                      href={duplicate.candidate_web_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="max-w-xs truncate text-xs font-semibold text-[#343C6A] hover:text-[#2D60FF]"
                    >
                      {duplicate.candidate_title}
                    </a>
                    <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 font-mono text-[10px] font-bold text-amber-700">
                      {pct(duplicate.similarity_score)} match
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Context bar with Author, Labels, Prompt-injection guard, and Description toggle */}
          <div className="px-5 py-2.5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-3 min-w-0">
                {/* Author card */}
                <div className="flex items-center gap-2">
                  <div className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-[#E8EEFF] text-xs font-bold text-[#2D60FF]">
                    {initials(issue.author_name || issue.author_username)}
                  </div>
                  <div className="flex items-center gap-1.5 text-xs">
                    <span className="font-bold text-[#343C6A]">
                      {issue.author_name || issue.author_username}
                    </span>
                    <span className="font-medium text-[#718EBF]">@{issue.author_username}</span>
                  </div>
                </div>

                {/* Current labels */}
                {issue.labels.length > 0 && (
                  <div className="hidden sm:flex items-center gap-1.5 border-l border-[#E6EFF5] pl-3">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-[#718EBF]">
                      Labels:
                    </span>
                    <div className="flex flex-wrap gap-1">
                      {issue.labels.map((label) => (
                        <span
                          key={label}
                          className="rounded-md border border-[#E6EFF5] bg-[#F5F7FA] px-2 py-0.5 font-mono text-[10.5px] font-medium text-[#343C6A]"
                        >
                          {label}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div className="flex items-center gap-2.5 shrink-0">
                <div className="hidden md:flex items-center gap-1.5 rounded-lg border border-emerald-200/80 bg-[#E7F7EF]/60 px-2.5 py-1 text-[10.5px] font-medium text-emerald-800">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                  Prompt-injection sanitized · zero GitLab tool bindings
                </div>

                <button
                  type="button"
                  onClick={() => setDescExpanded((v) => !v)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-[#E6EFF5] bg-[#F5F7FA] px-3 py-1 text-xs font-semibold text-[#343C6A] hover:bg-[#E8EEFF] hover:text-[#2D60FF] transition-colors"
                  title={descExpanded ? 'Collapse issue description' : 'Expand issue description'}
                >
                  <span className="font-medium text-[#718EBF] text-[11px]">Issue description</span>
                  {descExpanded ? (
                    <ChevronUp className="h-3.5 w-3.5 text-[#2D60FF]" />
                  ) : (
                    <ChevronDown className="h-3.5 w-3.5 text-[#2D60FF]" />
                  )}
                </button>
              </div>
            </div>

            {/* Horizontal Issue Description Container */}
            {descExpanded && (
              <div className="mt-2.5 rounded-xl border border-[#E6EFF5] bg-[#F8FAFC] p-3.5 text-xs text-[#343C6A] max-h-44 overflow-y-auto leading-relaxed shadow-2xs">
                <SafeMarkdown>{issue.description}</SafeMarkdown>
              </div>
            )}
          </div>
        </div>

        {/* Bottom: Solution Generation */}
        <div className="flex min-h-0 flex-1 flex-col bg-white overflow-hidden">
          <div className="shrink-0 border-b border-[#E6EFF5] bg-white px-5 pt-3 pb-2.5">
            <Tabs
              ariaLabel="Workbench sections"
              items={[
                { id: 'diagnosis', label: 'Diagnosis' },
                { id: 'thread', label: 'Thread', count: issue.notes.length },
                { id: 'actions', label: 'Actions', count: openActions.length },
              ]}
              value={tab}
              onChange={setTab}
            />
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-5 bg-[#F5F7FA]">
            {tab === 'diagnosis' && (
              <div className="space-y-4">
                {!triage && (
                  <EmptyState
                    icon={<Sparkles className="h-6 w-6 text-[#718EBF]" />}
                    title="AI triage pending"
                    description="The triage pipeline is still running for this issue."
                  />
                )}

                {triage && (
                  <>
                    {triage.abstained && (
                      <div className="rounded-2xl border border-rose-200 bg-rose-50/70 p-4 shadow-xs">
                        <div className="flex items-center gap-1.5 text-xs font-bold text-rose-700">
                          <AlertTriangle className="h-4 w-4" />
                          Low-confidence answer withheld — RAG confidence below 0.65
                        </div>
                        <p className="mt-1 text-[11px] leading-relaxed text-rose-600/90">
                          The copilot abstained instead of inventing an answer. This issue is eligible for the Docs
                          Drift Radar and a documentation draft.
                        </p>
                      </div>
                    )}

                    <section className="rounded-2xl border border-[#E6EFF5] bg-white shadow-xs overflow-hidden">
                      <div className="border-b border-[#E6EFF5] bg-[#FAFCFE] px-4 py-3 flex items-center justify-between">
                        <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#343C6A]">
                          <Sparkles className="h-3.5 w-3.5 text-[#2D60FF]" />
                          AI diagnostic assessment
                        </h3>
                        <div className="flex flex-wrap items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => setShowConfidenceBreakdown((v) => !v)}
                            className="inline-flex items-center gap-1 rounded-full px-1 py-0.5 transition-all cursor-pointer hover:ring-2 hover:ring-[#2D60FF]/25"
                            title="Click to toggle grounding & reliability breakdown"
                          >
                            <Badge variant={confidenceTone(confidence)} size="xs" className="font-mono font-bold">
                              {pct(confidence)} confidence
                            </Badge>
                            <Info className="h-3 w-3 text-[#718EBF]" />
                          </button>
                          <span className="rounded-full bg-[#E8EEFF] px-2.5 py-0.5 text-[10px] font-bold uppercase text-[#2D60FF]">
                            {triage.category}
                          </span>
                          <Badge variant={priorityTone(triage.priority)} size="xs" className="font-mono font-bold">
                            {triage.priority}
                          </Badge>
                        </div>
                      </div>

                      <div className="space-y-3 p-4">
                        <ProgressBar
                          value={confidence ?? 0}
                          tone={confidenceBarTone(confidence)}
                          label="Confidence"
                        />

                        {showConfidenceBreakdown && (
                          <div className="rounded-xl border border-[#2D60FF]/25 bg-[#F5F8FF] p-3 text-xs space-y-2 animate-in fade-in duration-200">
                            <div className="flex items-center justify-between border-b border-[#2D60FF]/15 pb-1.5">
                              <span className="font-bold text-[#343C6A] flex items-center gap-1.5">
                                <Sparkles className="h-3.5 w-3.5 text-[#2D60FF]" /> Grounding & Reliability Breakdown
                              </span>
                              <span className="text-[10px] font-mono text-[#718EBF]">OmniRoute RAG Core</span>
                            </div>
                            <div className="grid grid-cols-2 gap-2 text-[11px]">
                              <div>
                                <span className="text-[10px] uppercase tracking-wider text-[#718EBF] block">RAG Max Score</span>
                                <span className="font-mono font-bold text-[#343C6A]">
                                  {triage.rag_max_score !== null && triage.rag_max_score !== undefined ? pct(triage.rag_max_score) : 'N/A'}
                                </span>
                              </div>
                              <div>
                                <span className="text-[10px] uppercase tracking-wider text-[#718EBF] block">Grounding Status</span>
                                <span className={cn('font-bold', triage.abstained ? 'text-rose-600' : 'text-emerald-600')}>
                                  {triage.abstained ? 'Abstained (<0.65 floor)' : 'Verified against Docs'}
                                </span>
                              </div>
                              <div>
                                <span className="text-[10px] uppercase tracking-wider text-[#718EBF] block">Security Guard</span>
                                <span className="font-bold text-emerald-600">
                                  {triage.redaction_applied ? 'PII/Secret Redacted' : 'Prompt-Injection Sanitized'}
                                </span>
                              </div>
                              <div>
                                <span className="text-[10px] uppercase tracking-wider text-[#718EBF] block">Approval Policy</span>
                                <span className="font-bold text-[#2D60FF]">
                                  {triage.requires_human_approval ? 'Human-Gated' : 'Autonomous'}
                                </span>
                              </div>
                            </div>
                          </div>
                        )}

                        <p className="text-[12.5px] font-semibold leading-relaxed text-[#343C6A]">{triage.summary}</p>
                        {triage.root_cause_analysis && (
                          <div className="rounded-xl border border-[#E6EFF5] bg-[#F8FAFC] p-3.5 shadow-2xs">
                            <span className="text-[10px] font-bold uppercase tracking-wider text-[#718EBF] block mb-1">
                              Root cause analysis
                            </span>
                            <SafeMarkdown compact className="text-xs text-[#343C6A] leading-relaxed">
                              {triage.root_cause_analysis}
                            </SafeMarkdown>
                          </div>
                        )}

                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 pt-1">
                          <MetaCell label="Component" value={triage.component || '—'} />
                          <MetaCell
                            label="RAG score"
                            value={
                              triage.rag_max_score !== null && triage.rag_max_score !== undefined
                                ? pct(triage.rag_max_score)
                                : '—'
                            }
                          />
                          <MetaCell label="Latency" value={triage.latency_ms ? `${triage.latency_ms} ms` : '—'} />
                          <MetaCell label="Approval" value={triage.approval_status} />
                        </div>
                      </div>
                    </section>

                    {triage.cited_docs.length > 0 && (
                      <div className="space-y-2">
                        <span className="text-[11px] font-bold uppercase tracking-wider text-[#718EBF] flex items-center gap-1.5">
                          <BookOpen className="h-3.5 w-3.5 text-[#2D60FF]" />
                          Cited Documentation & Academy ({triage.cited_docs.length})
                        </span>
                        <ul className="space-y-2">
                          {triage.cited_docs.map((doc, index) => (
                            <li
                              key={`${doc.url}-${index}`}
                              className="rounded-xl border border-[#E6EFF5] bg-white p-3.5 shadow-xs transition-all hover:border-[#CCDCE8]"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <a
                                  href={doc.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="flex min-w-0 items-center gap-1.5 text-xs font-bold text-[#2D60FF] hover:underline"
                                >
                                  <span className="truncate">{doc.title}</span>
                                  <ExternalLink className="h-3 w-3 shrink-0 text-[#718EBF]" />
                                </a>
                                <span
                                  className={cn(
                                    'shrink-0 rounded-full px-2 py-0.5 font-mono text-[10px] font-bold tabular-nums',
                                    scoreChipClass(doc.score)
                                  )}
                                >
                                  {pct(doc.score)}
                                </span>
                              </div>
                              {doc.section && (
                                <div className="mt-1 font-mono text-[10px] font-medium text-[#718EBF]">› {doc.section}</div>
                              )}
                              <SafeMarkdown compact className="mt-1.5 line-clamp-3 text-xs text-[#718EBF] leading-relaxed">
                                {doc.excerpt}
                              </SafeMarkdown>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {triage.diagnostic_runbook && (
                      <RunbookBox runbook={triage.diagnostic_runbook} onCopy={copyCommand} copied={copied} />
                    )}

                    {triage.suggested_labels.length > 0 && (
                      <div className="space-y-2">
                        <span className="text-[11px] font-bold uppercase tracking-wider text-[#718EBF] flex items-center gap-1.5">
                          <Tag className="h-3.5 w-3.5 text-[#2D60FF]" /> Labels to apply
                          <span className="normal-case tracking-normal text-[#718EBF] font-normal">(click to include / exclude)</span>
                        </span>
                        <div className="flex flex-wrap gap-1.5">
                          {triage.suggested_labels.map((label) => {
                            const active = labels.includes(label);
                            return (
                              <button
                                key={label}
                                type="button"
                                onClick={() => toggleLabel(label)}
                                aria-pressed={active}
                                className={cn(
                                  'rounded-lg border px-2.5 py-1 font-mono text-[11px] font-semibold transition-all duration-150',
                                  active
                                    ? 'border-emerald-300 bg-emerald-50 text-emerald-700 shadow-2xs'
                                    : 'border-[#E6EFF5] bg-white text-[#718EBF] line-through hover:text-[#343C6A]'
                                )}
                              >
                                +{label}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </>
                )}

                {/* Latest thread activity */}
                {issue.notes.length > 0 && (
                  <div className="space-y-2">
                    <span className="text-[11px] font-bold uppercase tracking-wider text-[#718EBF] flex items-center gap-1.5">
                      <History className="h-3.5 w-3.5" /> Latest thread activity ({issue.notes.length})
                    </span>
                    {issue.notes.slice(-3).map((note) => (
                      <article key={`diag-note-${note.id}`} className="rounded-xl border border-[#E6EFF5] bg-white p-3.5 shadow-xs">
                        <header className="mb-1.5 flex items-center gap-2">
                          <span className="text-xs font-bold text-[#343C6A]">
                            @{note.author_username}
                          </span>
                          {note.is_bot && <span className="rounded-full bg-[#E8EEFF] px-2 py-0.5 text-[9.5px] font-bold text-[#2D60FF]">bot</span>}
                          {note.is_internal && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[9.5px] font-bold text-amber-700">internal</span>}
                          <span className="ml-auto font-mono text-[10px] text-[#718EBF]">
                            {formatRelative(note.created_at)}
                          </span>
                        </header>
                        <SafeMarkdown compact className="text-xs text-[#718EBF] leading-relaxed">{note.body}</SafeMarkdown>
                      </article>
                    ))}
                  </div>
                )}
              </div>
            )}

            {tab === 'thread' && (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-[#718EBF] flex items-center gap-1.5">
                    <History className="h-3.5 w-3.5" /> GitLab comment thread
                  </span>
                  <span className="font-mono text-[11px] font-semibold tabular-nums text-[#718EBF]">{issue.notes.length} notes</span>
                </div>
                {issue.notes.length === 0 && (
                  <EmptyState title="No comments yet" description="Note Hooks and bot replies will appear here." />
                )}
                {issue.notes.map((note) => (
                  <article key={note.id} className="rounded-xl border border-[#E6EFF5] bg-white p-3.5 shadow-xs">
                    <header className="mb-2 flex items-center gap-2">
                      <span className="grid h-6 w-6 place-items-center rounded-lg bg-[#E8EEFF] text-[9.5px] font-bold text-[#2D60FF]">
                        {initials(note.author_name || note.author_username)}
                      </span>
                      <span className="text-xs font-bold text-[#343C6A]">
                        {note.author_name || note.author_username}
                      </span>
                      {note.is_bot && <span className="rounded-full bg-[#E8EEFF] px-2 py-0.5 text-[9.5px] font-bold text-[#2D60FF]">bot</span>}
                      {note.is_internal && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[9.5px] font-bold text-amber-700">internal</span>}
                      <span className="ml-auto font-mono text-[10px] text-[#718EBF]">
                        {formatRelative(note.created_at)}
                      </span>
                    </header>
                    <SafeMarkdown compact className="text-xs text-[#343C6A] leading-relaxed">{note.body}</SafeMarkdown>
                  </article>
                ))}
              </div>
            )}

            {tab === 'actions' && (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-[#718EBF] flex items-center gap-1.5">
                    <GitBranch className="h-3.5 w-3.5 text-[#2D60FF]" /> Proposed actions
                  </span>
                  <span className="font-mono text-[11px] font-semibold tabular-nums text-[#718EBF]">
                    {selectedActions.size}/{openActions.length} selected
                  </span>
                </div>
                {actions.length === 0 && (
                  <EmptyState title="No proposed actions" description="This triage produced no mutating operations." />
                )}
                {actions.map((action) => {
                  const open = isOpenAction(action);
                  const active = selectedActions.has(action.id);
                  const status = (action.status || '').toUpperCase();
                  return (
                    <div
                      key={action.id}
                      className={cn(
                        'rounded-xl border p-3.5 transition-all duration-150',
                        open && active
                          ? 'border-[#2D60FF] bg-[#F4F7FE] shadow-xs ring-1 ring-[#2D60FF]/20'
                          : 'border-[#E6EFF5] bg-white'
                      )}
                    >
                      <div className="flex items-center gap-2.5">
                        <input
                          type="checkbox"
                          aria-label={`Select ${action.action_type} action`}
                          checked={active}
                          disabled={!open}
                          onChange={() => toggleAction(action.id)}
                          className="h-4 w-4 rounded-md border-[#CCDCE8] text-[#2D60FF] accent-[#2D60FF] focus:ring-[#2D60FF]"
                        />
                        <span className="font-mono text-xs font-bold text-[#343C6A]">
                          {action.action_type.replace(/_/g, ' ')}
                        </span>
                        {action.is_destructive && (
                          <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[9.5px] font-bold text-rose-700">
                            destructive
                          </span>
                        )}
                        <Badge variant={actionTone(status)} size="xs" className="ml-auto font-mono font-bold">
                          {status || 'DRAFT'}
                        </Badge>
                      </div>

                      {action.execution_error && (
                        <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 font-mono text-[11px] text-rose-600">
                          {action.execution_error}
                        </p>
                      )}

                      <div className="mt-2 flex items-center justify-between border-t border-[#E6EFF5]/60 pt-2">
                        <span className="font-mono text-[10px] text-[#718EBF]">
                          retries: {action.retry_count} · {action.executed_at ? formatRelative(action.executed_at) : 'not executed'}
                        </span>
                        {status === 'FAILED' && (
                          <Button
                            variant="secondary"
                            size="xs"
                            loading={actionBusyId === action.id}
                            onClick={() => onRetryAction(action.id)}
                            className="rounded-xl border border-rose-200 bg-white"
                          >
                            <RotateCw className="h-3 w-3" /> Retry
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Proposed comment preview card with button to open modal */}
          <div className="shrink-0 border-t border-[#E6EFF5] bg-white p-3.5">
            <div className="flex items-center justify-between gap-3 rounded-xl border border-[#E6EFF5] bg-[#FAFCFE] p-3 shadow-2xs hover:border-[#CCDCE8] transition-all">
              <div className="flex min-w-0 items-center gap-2.5">
                <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-[#E8EEFF] text-[#2D60FF]">
                  <Pencil className="h-4 w-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-[#343C6A]">Proposed GitLab comment (editable)</span>
                    {dirty ? (
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 font-mono text-[9.5px] font-bold text-amber-700">
                        ✨ edited
                      </span>
                    ) : (
                      <span className="rounded-full border border-[#E6EFF5] bg-white px-2 py-0.5 font-mono text-[9.5px] font-medium text-[#718EBF]">
                        AI draft
                      </span>
                    )}
                  </div>
                  <p className="truncate text-[11px] text-[#718EBF] mt-0.5 font-mono">
                    {draftReply ? draftReply.split('\n')[0] : 'No comment drafted'}
                  </p>
                </div>
              </div>

              <div className="flex shrink-0 items-center gap-2">
                <Button
                  variant="secondary"
                  size="xs"
                  onClick={() => setIsCommentModalOpen(true)}
                  className="rounded-xl border border-[#2D60FF]/30 bg-[#E8EEFF] font-semibold text-[#2D60FF] hover:bg-[#2D60FF] hover:text-white transition-all px-3 py-1.5 shadow-2xs"
                >
                  <Pencil className="h-3 w-3" /> Edit in Modal <Kbd className="ml-1">E</Kbd>
                </Button>
              </div>
            </div>
          </div>

          {/* Sticky action bar */}
          <div className="shrink-0 border-t border-[#E6EFF5] bg-[#FAFCFE] px-4 py-3 space-y-2">
            <div className="flex items-center justify-between text-[11px] text-[#718EBF]">
              <div className="flex items-center gap-2">
                <span className="flex items-center gap-1"><Kbd>A</Kbd> approve</span>
                <span className="flex items-center gap-1"><Kbd>C</Kbd> clone</span>
                <span className="flex items-center gap-1"><Kbd>E</Kbd> edit</span>
              </div>
              {selectedDestructive && (
                <span className="flex items-center gap-1 text-rose-600 font-semibold text-[11px]">
                  <AlertTriangle className="h-3.5 w-3.5" /> destructive action included
                </span>
              )}
            </div>

            <div className="flex items-center justify-end gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => onReject(issue)}
                className="rounded-xl border border-rose-200 bg-rose-50 text-rose-600 hover:bg-rose-100 font-semibold px-3.5 py-2 text-xs"
              >
                <X className="h-3.5 w-3.5" /> Reject
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => onOpenCloneModal(issue)}
                className="rounded-xl border border-[#E6EFF5] bg-white text-[#343C6A] hover:bg-[#F5F7FA] font-semibold px-3.5 py-2 text-xs shadow-2xs whitespace-nowrap"
              >
                <Copy className="h-3.5 w-3.5 text-[#718EBF]" /> Clone / Escalate
              </Button>
              <Button
                variant={selectedDestructive ? 'danger' : 'success'}
                size="sm"
                loading={submitting || approving}
                disabled={openActions.length > 0 && selectedActions.size === 0}
                onClick={() => void runApprove()}
                title={
                  openActions.length > 0 && selectedActions.size === 0
                    ? 'Select at least one action to approve'
                    : 'Approve & execute the selected actions'
                }
                className={cn(
                  'rounded-xl font-bold px-4 py-2 shadow-md flex items-center gap-1.5 text-xs whitespace-nowrap',
                  selectedDestructive
                    ? 'bg-rose-600 hover:bg-rose-700 text-white shadow-rose-500/25'
                    : 'bg-[#2D60FF] hover:bg-blue-700 text-white shadow-blue-500/25'
                )}
              >
                <Check className="h-4 w-4" />
                Approve & Execute
              </Button>
            </div>
          </div>
        </div>
      </div>

      {/* Proposed GitLab comment (editable) Modal */}
      <Dialog
        open={isCommentModalOpen}
        onClose={() => setIsCommentModalOpen(false)}
        title="Proposed GitLab comment (editable)"
        description={`Review and edit the proposed resolution comment for GitLab #${issue.iid}. Human edits automatically generate golden examples for future similar issues.`}
        size="lg"
        footer={
          <div className="flex w-full items-center justify-between">
            <div className="flex items-center gap-2 text-xs text-[#718EBF]">
              <span><Kbd>Esc</Kbd> to close</span>
              {dirty && (
                <span className="text-amber-600 font-semibold">
                  ✨ Feeds golden examples on approve
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setIsCommentModalOpen(false)}
              >
                Close
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => setIsCommentModalOpen(false)}
                className="bg-[#2D60FF] text-white hover:bg-blue-700 rounded-xl px-4 font-bold text-xs"
              >
                Done Editing
              </Button>
            </div>
          </div>
        }
      >
        <div className="space-y-3">
          {/* Modal Toolbar: Status, Reset, Mode Switcher */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E6EFF5] bg-[#FAFCFE] px-3.5 py-2">
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold text-[#343C6A] flex items-center gap-1.5">
                <Pencil className="h-3.5 w-3.5 text-[#2D60FF]" /> Comment Composer
              </span>
              {dirty && (
                <span className="rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 font-mono text-[10px] font-bold text-amber-700">
                  ✨ edited — feeds golden examples
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              {dirty && (
                <Button
                  variant="ghost"
                  size="xs"
                  onClick={() => setDraftReply(originalReply)}
                  className="text-xs text-rose-600 hover:text-rose-700"
                >
                  <Trash2 className="h-2.5 w-2.5" /> Reset
                </Button>
              )}
              <div className="flex rounded-lg border border-[#E6EFF5] bg-[#F5F7FA] p-0.5">
                <button
                  type="button"
                  onClick={() => setComposerMode('edit')}
                  className={cn(
                    'rounded-md px-2.5 py-1 text-xs font-bold transition-all',
                    composerMode === 'edit'
                      ? 'bg-white text-[#2D60FF] shadow-2xs'
                      : 'text-[#718EBF] hover:text-[#343C6A]'
                  )}
                >
                  Edit
                </button>
                <button
                  type="button"
                  onClick={() => setComposerMode('diff')}
                  className={cn(
                    'rounded-md px-2.5 py-1 text-xs font-bold transition-all flex items-center gap-1',
                    composerMode === 'diff'
                      ? 'bg-white text-[#2D60FF] shadow-2xs'
                      : 'text-[#718EBF] hover:text-[#343C6A]'
                  )}
                >
                  <GitCompare className="h-3 w-3" /> Diff
                </button>
                <button
                  type="button"
                  onClick={() => setComposerMode('preview')}
                  className={cn(
                    'rounded-md px-2.5 py-1 text-xs font-bold transition-all flex items-center gap-1',
                    composerMode === 'preview'
                      ? 'bg-white text-[#2D60FF] shadow-2xs'
                      : 'text-[#718EBF] hover:text-[#343C6A]'
                  )}
                >
                  <Eye className="h-3 w-3" /> Preview
                </button>
              </div>
            </div>
          </div>

          {/* Formatting Toolbar */}
          {composerMode === 'edit' && (
            <div className="flex items-center gap-1 rounded-xl border border-[#E6EFF5] bg-[#FAFCFE]/70 px-3 py-1.5 text-xs">
              <button
                type="button"
                title="Bold (**text**)"
                onClick={() => insertFormatting('**', '**')}
                className="rounded px-2.5 py-1 font-bold text-[#343C6A] hover:bg-white hover:shadow-2xs transition-all"
              >
                B
              </button>
              <button
                type="button"
                title="Italic (*text*)"
                onClick={() => insertFormatting('*', '*')}
                className="rounded px-2.5 py-1 font-serif italic text-[#343C6A] hover:bg-white hover:shadow-2xs transition-all"
              >
                I
              </button>
              <button
                type="button"
                title="Inline Code (`code`)"
                onClick={() => insertFormatting('`', '`')}
                className="rounded px-2.5 py-1 font-mono text-xs text-[#343C6A] hover:bg-white hover:shadow-2xs transition-all"
              >
                &lt;/&gt;
              </button>
              <button
                type="button"
                title="Code Block"
                onClick={() => insertFormatting('```bash\n', '\n```')}
                className="rounded px-2.5 py-1 font-mono text-xs text-[#343C6A] hover:bg-white hover:shadow-2xs transition-all"
              >
                Block
              </button>
              {triage?.diagnostic_runbook?.commands && triage.diagnostic_runbook.commands.length > 0 && (
                <button
                  type="button"
                  title="Append Diagnostic Runbook Commands"
                  onClick={() => {
                    const runbookSnippet = `\n\n#### Diagnostic Commands:\n\`\`\`bash\n${triage.diagnostic_runbook!.commands.map((c) => `# ${c.label}\n${c.command}`).join('\n\n')}\n\`\`\``;
                    setDraftReply((prev) => prev + runbookSnippet);
                  }}
                  className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-[#E6EFF5] bg-white px-2.5 py-1 text-xs font-bold text-[#2D60FF] hover:bg-[#E8EEFF] shadow-2xs transition-all"
                >
                  <Terminal className="h-3.5 w-3.5" /> + Insert Runbook
                </button>
              )}
            </div>
          )}

          {/* Modal Editor / Diff / Preview Container */}
          <div className="rounded-xl border border-[#E6EFF5] bg-white overflow-hidden shadow-2xs">
            {composerMode === 'edit' && (
              <textarea
                ref={composerRef}
                value={draftReply}
                onChange={(event) => setDraftReply(event.target.value)}
                rows={12}
                placeholder="Draft AI resolution reply..."
                aria-label="Draft AI resolution reply"
                className="w-full resize-y border-0 bg-transparent p-3.5 font-mono text-xs leading-relaxed text-[#343C6A] placeholder:text-[#718EBF]/60 focus:outline-none min-h-[260px]"
              />
            )}

            {composerMode === 'preview' && (
              <div className="min-h-[260px] max-h-[420px] overflow-y-auto p-4 text-xs text-[#343C6A] leading-relaxed">
                <SafeMarkdown>{draftReply}</SafeMarkdown>
              </div>
            )}

            {composerMode === 'diff' && (
              <div className="min-h-[260px] max-h-[420px] overflow-y-auto p-4 font-mono text-xs leading-relaxed space-y-1">
                {draftReply.trim() === originalReply.trim() ? (
                  <div className="py-12 text-center">
                    <p className="text-xs font-semibold text-[#343C6A]">Draft matches original AI suggestion</p>
                    <p className="mt-1 text-[11px] text-[#718EBF]">Switch to 'Edit' mode and make modifications to review additions and removals.</p>
                  </div>
                ) : (
                  <>
                    <div className="mb-2 flex items-center justify-between border-b border-[#E6EFF5] pb-1.5 text-[10.5px] font-semibold text-[#718EBF]">
                      <span className="text-emerald-700">+ Human additions</span>
                      <span className="text-rose-700">- Original AI removals</span>
                    </div>
                    {draftReply.split('\n').map((line, idx) => {
                      const inOrig = originalReply.split('\n').includes(line);
                      if (inOrig) {
                        return <div key={`diff-c-${idx}`} className="text-[#343C6A] pl-3">{line || ' '}</div>;
                      }
                      return (
                        <div key={`diff-c-${idx}`} className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-800 border-l-2 border-emerald-500">
                          + {line}
                        </div>
                      );
                    })}
                    {originalReply.split('\n').filter((l) => !draftReply.split('\n').includes(l)).map((line, idx) => (
                      <div key={`diff-d-${idx}`} className="rounded bg-rose-50 px-2 py-0.5 text-rose-700 line-through border-l-2 border-rose-400 opacity-75">
                        - {line}
                      </div>
                    ))}
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      </Dialog>
    </div>
  );
};

const MetaCell: React.FC<{ label: string; value: string }> = ({ label, value }) => (
  <div className="bg-[#F5F7FA] border border-[#E6EFF5] rounded-xl p-2.5">
    <div className="text-[10px] font-bold uppercase tracking-wider text-[#718EBF]">{label}</div>
    <div className="mt-1 truncate font-mono text-xs font-bold text-[#343C6A]">{value}</div>
  </div>
);

const RunbookBox: React.FC<{
  runbook: DiagnosticRunbook;
  onCopy: (command: string) => void;
  copied: string | null;
}> = ({ runbook, onCopy, copied }) => (
  <section className="bg-white rounded-2xl border border-[#E6EFF5] shadow-[0_4px_24px_rgba(223,230,242,0.65)] overflow-hidden">
    <div className="flex items-center justify-between border-b border-[#E6EFF5] bg-[#FAFCFE] px-4 py-3">
      <h3 className="flex items-center gap-1.5 text-xs font-bold text-[#2D60FF]">
        <Terminal className="h-4 w-4" /> Diagnostic Runbook (auto-runbook)
      </h3>
      <span
        className={cn(
          'inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold',
          runbook.read_only_verified
            ? 'bg-[#E7F7EF] text-[#16DBCC]'
            : 'bg-[#FFF0F2] text-rose-600'
        )}
      >
        <ShieldCheck className="h-3 w-3" />
        {runbook.read_only_verified ? 'Read-only verified' : 'Unverified commands'}
      </span>
    </div>

    <div className="space-y-3 p-4">
      <div>
        <p className="text-xs font-bold text-[#343C6A]">{runbook.title}</p>
        {runbook.summary && <p className="mt-1 text-xs leading-relaxed text-[#718EBF]">{runbook.summary}</p>}
      </div>

      {runbook.steps.length > 0 && (
        <ol className="list-decimal space-y-1 pl-4 text-xs text-[#718EBF]">
          {runbook.steps.map((step, index) => (
            <li key={index}>{step}</li>
          ))}
        </ol>
      )}

      {runbook.commands.length > 0 && (
        <div className="space-y-2">
          {runbook.commands.map((command, index) => (
            <div key={`${command.command}-${index}`} className="overflow-hidden rounded-xl border border-[#E6EFF5] bg-[#F5F7FA]">
              <div className="flex items-center justify-between border-b border-[#E6EFF5] bg-white px-3 py-1.5">
                <span className="flex items-center gap-1.5 font-mono text-[10px] font-semibold text-[#718EBF]">
                  <FileCode2 className="h-3 w-3 text-[#2D60FF]" />
                  {command.label} · {command.language}
                </span>
                <button
                  type="button"
                  onClick={() => onCopy(command.command)}
                  className="flex items-center gap-1 rounded-lg border border-[#E6EFF5] bg-[#F5F7FA] px-2 py-0.5 font-mono text-[10px] font-bold text-[#343C6A] transition-colors hover:bg-[#E8EEFF] hover:text-[#2D60FF]"
                >
                  {copied === command.command ? <CheckCheck className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                  {copied === command.command ? 'copied' : 'copy'}
                </button>
              </div>
              <pre className="overflow-x-auto p-3 font-mono text-[11px] leading-relaxed text-[#343C6A]">
                <code>{command.command}</code>
              </pre>
              {command.description && (
                <p className="border-t border-[#E6EFF5] bg-white px-3 py-1.5 text-[10px] text-[#718EBF]">
                  {command.description}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  </section>
);
