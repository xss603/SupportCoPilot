import React from 'react';
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCheck,
  Copy,
  ExternalLink,
  Eye,
  FileCode2,
  GitBranch,
  History,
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
  const [preview, setPreview] = React.useState(false);
  const [copied, setCopied] = React.useState<string | null>(null);
  const [submitting, setSubmitting] = React.useState(false);

  const actions = React.useMemo<ProposedAction[]>(() => {
    if (!issue) return [];
    if (issue.proposed_actions?.length) return issue.proposed_actions;
    return issue.triage?.proposed_actions ?? [];
  }, [issue]);

  // Reset tab/preview when switching to a different issue.
  React.useEffect(() => {
    if (!issue) return;
    setTab('diagnosis');
    setPreview(false);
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
        focusComposer();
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
      <div className="flex flex-1 flex-col items-center justify-center gap-2 p-8 text-center">
        <Sparkles className="h-8 w-8 text-accent/70" />
        <p className="text-xs font-medium text-fg">Select an issue from the Triage Queue</p>
        <p className="max-w-sm text-[11px] text-fg-muted">
          Navigate with <Kbd>J</Kbd> and <Kbd>K</Kbd> to inspect the AI resolution, cited docs and approval-gated
          actions.
        </p>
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
    <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-background">
      {/* Issue header / meta strip */}
      <div className="shrink-0 border-b border-border bg-panel/70">
        <div className="flex items-center justify-between gap-3 px-4 pt-2.5">
          <div className="flex min-w-0 items-center gap-2">
            <span className="shrink-0 rounded border border-border-strong bg-muted px-1.5 py-0.5 font-mono text-[10px] font-bold tabular-nums text-fg-muted">
              #{issue.iid}
            </span>
            <h2 className="truncate text-[13px] font-semibold tracking-tight text-fg">{issue.title}</h2>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <Button variant="ghost" size="xs" onClick={() => onReTriage(issue.id)} title="Re-run AI triage">
              <RotateCw className="h-3 w-3" /> Re-triage
            </Button>
            <a
              href={issue.web_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-6 items-center gap-1 rounded border border-border bg-elevated px-2 text-[10.5px] text-fg-muted transition-colors hover:border-border-strong hover:text-fg"
            >
              GitLab <ExternalLink className="h-2.5 w-2.5" />
            </a>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 pb-2 pt-1.5">
          {triage && (
            <>
              <Badge variant={priorityTone(triage.priority)} size="xs" className="font-mono">
                {triage.priority}
              </Badge>
              <Badge variant={statusTone(issue.status)} size="xs">
                {issue.status.replace(/_/g, ' ')}
              </Badge>
            </>
          )}
          {issue.redaction_applied && (
            <Badge variant="info" size="xs" title="Secrets and PII were masked before LLM dispatch">
              masked
            </Badge>
          )}
          {sla && (
            <Badge variant={slaTone(sla.status)} size="xs" className="font-mono">
              <Timer className="h-2.5 w-2.5" />
              {sla.status === 'ok' ? formatCountdown(sla.remaining_seconds) : sla.status.toUpperCase()}
            </Badge>
          )}
          <span aria-hidden="true" className="hidden h-3 w-px bg-border sm:block" />
          <span className="font-mono text-[9.5px] text-fg-subtle">project {issue.project_id}</span>
          <span aria-hidden="true" className="h-3 w-px bg-border" />
          <span className="font-mono text-[9.5px] text-fg-subtle">opened {formatRelative(issue.created_at)}</span>
          <span aria-hidden="true" className="h-3 w-px bg-border" />
          <span className="font-mono text-[9.5px] text-fg-subtle">
            {actions.length} proposed action{actions.length === 1 ? '' : 's'}
          </span>
        </div>
      </div>

      {/* Failed-action recovery banner.
          A GitLab write can fail transiently (5xx / timeout). The action then
          sits in FAILED and can be retried, but the retry control used to live
          only inside the Actions tab, which is hidden unless explicitly
          selected. Surface every FAILED action here, above the tab content, so
          the recovery path is always one click away regardless of the active
          tab. */}
      {failedActions.length > 0 && (
        <div className="shrink-0 border-b border-danger/30 bg-danger/10 px-4 py-2">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold text-danger">
            <AlertTriangle className="h-3.5 w-3.5" />
            {failedActions.length} GitLab action{failedActions.length === 1 ? '' : 's'} failed — retry to finish execution
          </div>
          <ul className="mt-1.5 space-y-1">
            {failedActions.map((action) => (
              <li key={action.id} className="flex items-center gap-2">
                <span className="font-mono text-[10.5px] font-medium text-fg">
                  {action.action_type.replace(/_/g, ' ')}
                </span>
                {action.execution_error && (
                  <span className="min-w-0 flex-1 truncate font-mono text-[9.5px] text-danger/90">
                    {action.execution_error}
                  </span>
                )}
                <Button
                  variant="secondary"
                  size="xs"
                  loading={actionBusyId === action.id}
                  onClick={() => onRetryAction(action.id)}
                >
                  <RotateCw className="h-3 w-3" /> Retry
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Body */}
      <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden lg:grid-cols-2">
        {/* Left: original context */}
        <div className="min-h-0 space-y-3 overflow-y-auto border-r border-border p-4">
          {issue.duplicates.length > 0 && (
            <div className="rounded-lg border border-pink/35 bg-pink/[0.07] p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-[11px] font-semibold text-pink">
                  <AlertTriangle className="h-3.5 w-3.5" /> Potential Duplicate / Related Issues Detected
                </span>
                <Badge variant="warning" size="xs">{issue.duplicates.length} match(es)</Badge>
              </div>
              <ul className="mt-2 space-y-1.5">
                {issue.duplicates.map((duplicate) => (
                  <li
                    key={duplicate.id}
                    className="flex items-center gap-2 rounded-md border border-pink/20 bg-background/40 px-2 py-1.5"
                  >
                    <span className="font-mono text-[10px] tabular-nums text-pink">
                      #{duplicate.candidate_iid}
                    </span>
                    <a
                      href={duplicate.candidate_web_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="min-w-0 flex-1 truncate text-[11px] text-fg hover:text-accent"
                    >
                      {duplicate.candidate_title}
                    </a>
                    <Badge variant="warning" size="xs" className="font-mono">
                      {pct(duplicate.similarity_score)} match
                    </Badge>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="surface flex items-center gap-2.5 p-2.5">
            <div className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-accent/20 text-[10px] font-bold text-accent">
              {initials(issue.author_name || issue.author_username)}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-[11px] font-medium text-fg">
                {issue.author_name || issue.author_username}
              </div>
              <div className="text-[9.5px] text-fg-subtle">@{issue.author_username}</div>
            </div>
            {issue.labels.length > 0 && (
              <div className="hidden shrink-0 font-mono text-[9.5px] text-fg-subtle sm:block">
                {issue.labels.length} labels
              </div>
            )}
          </div>

          {issue.labels.length > 0 && (
            <div className="space-y-1.5">
              <SectionLabel>Current labels</SectionLabel>
              <div className="flex flex-wrap gap-1">
                {issue.labels.map((label) => (
                  <Badge key={label} variant="outline" size="xs" className="font-mono">
                    {label}
                  </Badge>
                ))}
              </div>
            </div>
          )}

          <div className="space-y-1.5">
            <SectionLabel>Issue description</SectionLabel>
            <div className="surface p-3">
              <SafeMarkdown>{issue.description}</SafeMarkdown>
            </div>
          </div>

          <div className="flex items-center justify-between rounded-md border border-border bg-panel/60 px-2.5 py-2 text-[10px] text-fg-subtle">
            <span className="flex items-center gap-1.5">
              <ShieldCheck className="h-3 w-3 text-success" />
              Prompt-injection sanitized · zero GitLab tool bindings
            </span>
            <a href={issue.web_url} target="_blank" rel="noopener noreferrer" className="text-fg-muted hover:text-accent">
              open #{issue.iid}
            </a>
          </div>
        </div>

        {/* Right: workbench */}
        <div className="flex min-h-0 flex-col">
          <div className="shrink-0 bg-panel/60">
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

          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {tab === 'diagnosis' && (
              <div className="space-y-4">
                {!triage && (
                  <EmptyState
                    icon={<Sparkles className="h-6 w-6" />}
                    title="AI triage pending"
                    description="The triage pipeline is still running for this issue."
                  />
                )}

                {triage && (
                  <>
                    {triage.abstained && (
                      <div className="rounded-lg border border-danger/40 bg-danger/10 p-3">
                        <div className="flex items-center gap-1.5 text-[11px] font-semibold text-danger">
                          <AlertTriangle className="h-3.5 w-3.5" />
                          Low-confidence answer withheld — RAG confidence below 0.65
                        </div>
                        <p className="mt-1 text-[10.5px] leading-snug text-fg-muted">
                          The copilot abstained instead of inventing an answer. This issue is eligible for the Docs
                          Drift Radar and a documentation draft.
                        </p>
                      </div>
                    )}

                    <section className="surface">
                      <div className="surface-header">
                        <h3 className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-fg">
                          <Sparkles className="h-3.5 w-3.5 text-accent" />
                          AI diagnostic assessment
                        </h3>
                        <div className="flex flex-wrap items-center justify-end gap-1">
                          <Badge variant={confidenceTone(confidence)} size="xs" className="font-mono">
                            {pct(confidence)} confidence
                          </Badge>
                          <Badge variant="accent" size="xs" className="uppercase">
                            {triage.category}
                          </Badge>
                          <Badge variant={priorityTone(triage.priority)} size="xs" className="font-mono">
                            {triage.priority}
                          </Badge>
                        </div>
                      </div>

                      <div className="space-y-2.5 p-3.5">
                        <ProgressBar
                          value={confidence ?? 0}
                          tone={confidenceBarTone(confidence)}
                          label="Confidence"
                        />

                        <p className="text-[11.5px] font-medium leading-snug text-fg">{triage.summary}</p>
                        {triage.root_cause_analysis && (
                          <div className="rounded-md border border-border bg-elevated p-2.5">
                            <SectionLabel>Root cause analysis</SectionLabel>
                            <SafeMarkdown compact className="mt-1">
                              {triage.root_cause_analysis}
                            </SafeMarkdown>
                          </div>
                        )}

                        <div className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-border bg-border sm:grid-cols-4">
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
                      <div className="space-y-1.5">
                        <SectionLabel>
                          <BookOpen className="h-3 w-3 text-accent" />
                          Cited Documentation & Academy ({triage.cited_docs.length})
                        </SectionLabel>
                        <ul className="overflow-hidden rounded-lg border border-border bg-panel">
                          {triage.cited_docs.map((doc, index) => (
                            <li
                              key={`${doc.url}-${index}`}
                              className={cn('px-3 py-2', index > 0 && 'border-t border-border/70')}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <a
                                  href={doc.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="flex min-w-0 items-center gap-1 text-[11px] font-medium text-accent hover:underline"
                                >
                                  <span className="truncate">{doc.title}</span>
                                  <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                                </a>
                                <span
                                  className={cn(
                                    'shrink-0 rounded border px-1.5 py-[1px] font-mono text-[9.5px] font-semibold tabular-nums',
                                    scoreChipClass(doc.score)
                                  )}
                                >
                                  {pct(doc.score)}
                                </span>
                              </div>
                              {doc.section && (
                                <div className="mt-0.5 font-mono text-[9.5px] text-fg-subtle">› {doc.section}</div>
                              )}
                              <SafeMarkdown compact className="mt-1 line-clamp-3 text-fg-muted">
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
                      <div className="space-y-1.5">
                        <SectionLabel>
                          <Tag className="h-3 w-3 text-accent" /> Labels to apply
                          <span className="normal-case tracking-normal text-fg-subtle">(click to include / exclude)</span>
                        </SectionLabel>
                        <div className="flex flex-wrap gap-1">
                          {triage.suggested_labels.map((label) => {
                            const active = labels.includes(label);
                            return (
                              <button
                                key={label}
                                type="button"
                                onClick={() => toggleLabel(label)}
                                aria-pressed={active}
                                className={cn(
                                  'rounded border px-2 py-0.5 font-mono text-[10px] transition-colors',
                                  active
                                    ? 'border-success/40 bg-success/15 text-success'
                                    : 'border-border text-fg-subtle line-through hover:text-fg-muted'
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

                {/* Latest thread activity is surfaced on the diagnosis tab so a
                    follow-up comment is visible without switching tabs. */}
                {issue.notes.length > 0 && (
                  <div className="space-y-1.5">
                    <SectionLabel>
                      <History className="h-3 w-3" /> Latest thread activity ({issue.notes.length})
                    </SectionLabel>
                    {issue.notes.slice(-3).map((note) => (
                      <article key={`diag-note-${note.id}`} className="surface p-2.5">
                        <header className="mb-1 flex items-center gap-1.5">
                          <span className="text-[10.5px] font-medium text-fg">
                            @{note.author_username}
                          </span>
                          {note.is_bot && <Badge variant="accent" size="xs">bot</Badge>}
                          {note.is_internal && <Badge variant="warning" size="xs">internal</Badge>}
                          <span className="ml-auto font-mono text-[9px] text-fg-subtle">
                            {formatRelative(note.created_at)}
                          </span>
                        </header>
                        <SafeMarkdown compact className="text-fg-muted">{note.body}</SafeMarkdown>
                      </article>
                    ))}
                  </div>
                )}
              </div>
            )}

            {tab === 'thread' && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <SectionLabel>
                    <History className="h-3 w-3" /> GitLab comment thread
                  </SectionLabel>
                  <span className="font-mono text-[9.5px] tabular-nums text-fg-subtle">{issue.notes.length} notes</span>
                </div>
                {issue.notes.length === 0 && (
                  <EmptyState title="No comments yet" description="Note Hooks and bot replies will appear here." />
                )}
                {issue.notes.map((note) => (
                  <article key={note.id} className="surface p-2.5">
                    <header className="mb-1.5 flex items-center gap-1.5">
                      <span className="grid h-5 w-5 place-items-center rounded-full bg-muted text-[8.5px] font-bold text-fg-muted">
                        {initials(note.author_name || note.author_username)}
                      </span>
                      <span className="text-[10.5px] font-medium text-fg">
                        {note.author_name || note.author_username}
                      </span>
                      {note.is_bot && <Badge variant="accent" size="xs">bot</Badge>}
                      {note.is_internal && <Badge variant="warning" size="xs">internal</Badge>}
                      <span className="ml-auto font-mono text-[9px] text-fg-subtle">
                        {formatRelative(note.created_at)}
                      </span>
                    </header>
                    <SafeMarkdown compact>{note.body}</SafeMarkdown>
                  </article>
                ))}
              </div>
            )}

            {tab === 'actions' && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <SectionLabel>
                    <GitBranch className="h-3 w-3" /> Proposed actions
                  </SectionLabel>
                  <span className="font-mono text-[9.5px] tabular-nums text-fg-subtle">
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
                        'rounded-lg border bg-panel p-2.5 transition-colors',
                        open && active ? 'border-accent/40 bg-accent/[0.04]' : 'border-border'
                      )}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          aria-label={`Select ${action.action_type} action`}
                          checked={active}
                          disabled={!open}
                          onChange={() => toggleAction(action.id)}
                          className="h-3.5 w-3.5 rounded border-border-strong accent-accent"
                        />
                        <span className="font-mono text-[10.5px] font-medium text-fg">
                          {action.action_type.replace(/_/g, ' ')}
                        </span>
                        {action.is_destructive && (
                          <Badge variant="danger" size="xs">
                            destructive
                          </Badge>
                        )}
                        <Badge variant={actionTone(status)} size="xs" className="ml-auto font-mono">
                          {status || 'DRAFT'}
                        </Badge>
                      </div>

                      {action.execution_error && (
                        <p className="mt-1.5 rounded border border-danger/30 bg-danger/10 px-2 py-1 font-mono text-[10px] text-danger">
                          {action.execution_error}
                        </p>
                      )}

                      <div className="mt-1.5 flex items-center justify-between">
                        <span className="font-mono text-[9px] text-fg-subtle">
                          retries: {action.retry_count} · {action.executed_at ? formatRelative(action.executed_at) : 'not executed'}
                        </span>
                        {status === 'FAILED' && (
                          <Button
                            variant="secondary"
                            size="xs"
                            loading={actionBusyId === action.id}
                            onClick={() => onRetryAction(action.id)}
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

          {/* Composer editor card */}
          <div className="shrink-0 border-t border-border bg-panel/60 p-3">
            <div className="overflow-hidden rounded-lg border border-border bg-panel shadow-card focus-within:border-accent/50">
              <div className="flex items-center justify-between gap-2 border-b border-border bg-elevated/50 px-3 py-1.5">
                <SectionLabel>
                  <Pencil className="h-3 w-3" /> Proposed GitLab comment (editable)
                </SectionLabel>
                <div className="flex items-center gap-1.5">
                  {dirty && <Badge variant="warning" size="xs">edited — feeds golden examples</Badge>}
                  {dirty && (
                    <Button variant="ghost" size="xs" onClick={() => setDraftReply(originalReply)}>
                      <Trash2 className="h-2.5 w-2.5" /> Reset
                    </Button>
                  )}
                  <Button variant="ghost" size="xs" onClick={() => setPreview((value) => !value)}>
                    {preview ? <Pencil className="h-2.5 w-2.5" /> : <Eye className="h-2.5 w-2.5" />}
                    {preview ? 'Edit' : 'Preview'}
                  </Button>
                </div>
              </div>

              {preview ? (
                <div className="max-h-40 overflow-y-auto p-2.5">
                  <SafeMarkdown>{draftReply}</SafeMarkdown>
                </div>
              ) : (
                <textarea
                  ref={composerRef}
                  value={draftReply}
                  onChange={(event) => setDraftReply(event.target.value)}
                  rows={5}
                  placeholder="Draft AI resolution reply..."
                  aria-label="Draft AI resolution reply"
                  className="w-full resize-y border-0 bg-transparent px-3 py-2 font-mono text-[11.5px] leading-relaxed text-fg placeholder:text-fg-subtle focus:outline-none"
                />
              )}
            </div>
          </div>

          {/* Sticky action bar */}
          <div className="shrink-0 border-t border-border bg-elevated/60 px-3.5 py-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5 text-[9.5px] text-fg-subtle">
                <span className="flex items-center gap-1"><Kbd>A</Kbd> approve</span>
                <span className="flex items-center gap-1"><Kbd>C</Kbd> clone</span>
                <span className="flex items-center gap-1"><Kbd>E</Kbd> edit</span>
                {selectedDestructive && (
                  <span className="ml-1 flex items-center gap-1 text-danger">
                    <AlertTriangle className="h-2.5 w-2.5" /> includes a destructive action
                  </span>
                )}
              </div>

              <div className="flex items-center gap-1.5">
                <Button variant="secondary" size="sm" onClick={() => onReject(issue)}>
                  <X className="h-3 w-3" /> Reject
                </Button>
                <Button variant="secondary" size="sm" onClick={() => onOpenCloneModal(issue)}>
                  <Copy className="h-3 w-3" /> Clone / Escalate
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
                >
                  <Check className="h-3.5 w-3.5" />
                  Approve & Execute
                </Button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

const MetaCell: React.FC<{ label: string; value: string }> = ({ label, value }) => (
  <div className="bg-panel px-2.5 py-1.5">
    <div className="text-[8.5px] font-semibold uppercase tracking-[0.12em] text-fg-subtle">{label}</div>
    <div className="mt-0.5 truncate font-mono text-[10.5px] text-fg">{value}</div>
  </div>
);

const RunbookBox: React.FC<{
  runbook: DiagnosticRunbook;
  onCopy: (command: string) => void;
  copied: string | null;
}> = ({ runbook, onCopy, copied }) => (
  <section className="surface">
    <div className="surface-header">
      <h3 className="flex items-center gap-1.5 text-[11px] font-semibold text-info">
        <Terminal className="h-3.5 w-3.5" /> Diagnostic Runbook (auto-runbook)
      </h3>
      <Badge variant={runbook.read_only_verified ? 'success' : 'danger'} size="xs">
        <ShieldCheck className="h-2.5 w-2.5" />
        {runbook.read_only_verified ? 'Read-only verified' : 'Unverified commands'}
      </Badge>
    </div>

    <div className="space-y-2 p-3.5">
      <div>
        <p className="text-[11px] font-medium text-fg">{runbook.title}</p>
        {runbook.summary && <p className="mt-0.5 text-[10.5px] leading-snug text-fg-muted">{runbook.summary}</p>}
      </div>

      {runbook.steps.length > 0 && (
        <ol className="list-decimal space-y-1 pl-4 text-[10.5px] text-fg-muted">
          {runbook.steps.map((step, index) => (
            <li key={index}>{step}</li>
          ))}
        </ol>
      )}

      {runbook.commands.length > 0 && (
        <div className="space-y-1.5">
          {runbook.commands.map((command, index) => (
            <div key={`${command.command}-${index}`} className="overflow-hidden rounded-md border border-border bg-background">
              <div className="flex items-center justify-between border-b border-border/70 bg-elevated/40 px-2 py-1">
                <span className="flex items-center gap-1 font-mono text-[9.5px] text-fg-subtle">
                  <FileCode2 className="h-2.5 w-2.5" />
                  {command.label} · {command.language}
                </span>
                <button
                  type="button"
                  onClick={() => onCopy(command.command)}
                  className="flex items-center gap-1 rounded px-1 py-0.5 font-mono text-[9.5px] text-fg-subtle transition-colors hover:bg-muted hover:text-fg"
                >
                  {copied === command.command ? <CheckCheck className="h-2.5 w-2.5 text-success" /> : <Copy className="h-2.5 w-2.5" />}
                  {copied === command.command ? 'copied' : 'copy'}
                </button>
              </div>
              <pre className="overflow-x-auto px-2.5 py-1.5 font-mono text-[10.5px] leading-relaxed text-fg">
                <code>{command.command}</code>
              </pre>
              {command.description && (
                <p className="border-t border-border/70 px-2.5 py-1 text-[9.5px] text-fg-subtle">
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
