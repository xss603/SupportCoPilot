import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight, ExternalLink, GitBranch, Info, Link2, Tag } from 'lucide-react';
import { fetchRules } from '../api';
import { cn } from '../lib/utils';
import { Badge, Button, Dialog, Field, Input, Label, Textarea, Toggle } from './ui';
import type { CloneIssueRequest, IssueDetail } from '../types';

interface CloneTicketModalProps {
  issue?: IssueDetail;
  isOpen: boolean;
  onClose: () => void;
  onClone: (issueId: string, payload: CloneIssueRequest) => Promise<void>;
  isSubmitting: boolean;
}

const suggestions = ['escalated', 'needs-triage', 'sla-hold'];

export const CloneTicketModal: React.FC<CloneTicketModalProps> = ({
  issue,
  isOpen,
  onClose,
  onClone,
  isSubmitting,
}) => {
  const rulesQuery = useQuery({
    queryKey: ['rules'],
    queryFn: fetchRules,
    enabled: isOpen,
    staleTime: 60_000,
    retry: 0,
  });

  const [targetProjectId, setTargetProjectId] = React.useState<number>(0);
  const [title, setTitle] = React.useState('');
  const [context, setContext] = React.useState('');
  const [labels, setLabels] = React.useState<string[]>([]);
  const [inheritLabels, setInheritLabels] = React.useState(true);
  const [crossLink, setCrossLink] = React.useState(true);
  const [executeNow, setExecuteNow] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!isOpen || !issue) return;
    setTargetProjectId(issue.project_id);
    setTitle(`[Escalated] ${issue.title}`);
    setContext(
      [
        `Escalated from ${issue.web_url}`,
        '',
        '## Original description',
        (issue.description || '(no description)').slice(0, 1200),
        '',
        '## AI triage summary',
        issue.triage?.summary || '(triage pending)',
      ].join('\n')
    );
    setLabels(Array.from(new Set([...(issue.labels || []), 'escalated'])));
    setInheritLabels(true);
    setCrossLink(true);
    setExecuteNow(true);
    setError(null);
  }, [isOpen, issue]);

  // All hooks above run unconditionally; the component is inert while closed.
  if (!isOpen || !issue) return null;

  const routingRules = rulesQuery.data?.routing_rules ?? [];
  const selectedRule = routingRules.find((rule) => rule.target_project_id === targetProjectId);

  const toggleLabel = (label: string) => {
    setLabels((current) =>
      current.includes(label) ? current.filter((item) => item !== label) : [...current, label]
    );
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!issue) return;
    if (!targetProjectId || Number.isNaN(targetProjectId)) {
      setError('Choose a target project');
      return;
    }
    setError(null);
    try {
      await onClone(issue.id, {
        target_project_id: Number(targetProjectId),
        new_title: title.trim() || undefined,
        additional_context: context.trim() || undefined,
        inherit_labels: inheritLabels,
        cross_link: crossLink,
        execute_immediately: executeNow,
        source_issue_id: issue.id,
      });
    } catch (cloneError) {
      setError(cloneError instanceof Error ? cloneError.message : 'Escalation failed');
    }
  };

  return (
    <Dialog
      open={isOpen && Boolean(issue)}
      onClose={onClose}
      title={issue ? `Clone / Escalate Issue #${issue.iid}` : 'Clone / Escalate Issue'}
      description="Cross-repo escalation creates a new GitLab issue, inherits labels and cross-links both tickets."
      size="lg"
      footer={
        <>
          <Button variant="ghost" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            size="sm"
            type="submit"
            form="clone-ticket-form"
            loading={isSubmitting}
          >
            <ArrowRight className="h-3.5 w-3.5" />
            Create Escalated Issue
          </Button>
        </>
      }
    >
      <form id="clone-ticket-form" onSubmit={submit} className="space-y-4">
        {issue && (
          <div className="flex items-center justify-between gap-3 rounded-lg border border-border bg-elevated/60 px-3 py-2">
            <span className="min-w-0 truncate font-mono text-[10.5px] text-fg-muted">
              <span className="rounded border border-border bg-muted px-1 py-0.5 font-semibold text-fg">#{issue.iid}</span>{' '}
              {issue.title}
            </span>
            <a
              href={issue.web_url}
              target="_blank"
              rel="noopener noreferrer"
              className="shrink-0 text-[10.5px] text-accent hover:underline"
            >
              open <ExternalLink className="inline h-2.5 w-2.5" />
            </a>
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label="Target Project / Downstream Repo"
            htmlFor="clone-target"
            hint="Pick a routing target or type any GitLab project ID."
          >
            <Input
              id="clone-target"
              list="clone-target-options"
              type="number"
              min={1}
              placeholder="e.g. 86868711"
              value={targetProjectId || ''}
              onChange={(event) => setTargetProjectId(Number(event.target.value))}
              className="h-8 font-mono text-[11px]"
            />
            <datalist id="clone-target-options">
              {issue && <option value={issue.project_id}>Current project ({issue.project_id})</option>}
              {routingRules.map((rule) => (
                <option key={`${rule.id ?? rule.name}-${rule.target_project_id}`} value={rule.target_project_id}>
                  {rule.target_project_name || `Project ${rule.target_project_id}`} — {rule.name}
                </option>
              ))}
            </datalist>
          </Field>

          <div className="flex items-end pb-1">
            <label className="flex items-center gap-1.5 text-[11px] text-fg-muted">
              <input
                type="checkbox"
                checked={inheritLabels}
                onChange={(event) => setInheritLabels(event.target.checked)}
                className="h-3.5 w-3.5 rounded border-border-strong accent-accent"
              />
              Inherit labels from the source ticket
            </label>
          </div>
        </div>

        {selectedRule && (
          <div className="flex items-center gap-2 rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-[10.5px] text-accent">
            <GitBranch className="h-3.5 w-3.5" />
            Routing rule <span className="font-semibold">{selectedRule.name}</span> matched
            {selectedRule.category ? ` (${selectedRule.category})` : ''}
          </div>
        )}

        <Field label="Escalated ticket title" htmlFor="clone-title">
          <Input
            id="clone-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            required
            className="h-8 text-[11.5px]"
          />
        </Field>

        <div>
          <Label>Inherited labels</Label>
          <div className="flex flex-wrap gap-1">
            {Array.from(new Set([...labels, ...suggestions])).map((label) => {
              const active = labels.includes(label);
              return (
                <button
                  key={label}
                  type="button"
                  onClick={() => toggleLabel(label)}
                  aria-pressed={active}
                  className={cn(
                    'flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[10px] transition-colors',
                    active
                      ? 'border-accent/40 bg-accent/15 text-accent'
                      : 'border-border text-fg-subtle hover:border-border-strong hover:text-fg-muted'
                  )}
                >
                  <Tag className="h-2.5 w-2.5" />
                  {label}
                </button>
              );
            })}
          </div>
        </div>

        <Field label="Template & additional context" htmlFor="clone-context">
          <Textarea
            id="clone-context"
            rows={7}
            value={context}
            onChange={(event) => setContext(event.target.value)}
            placeholder="Add namespace, logs, or triage instructions for the downstream repo…"
            className="border-border bg-background text-[11px]"
          />
        </Field>

        <div className="space-y-2 rounded-lg border border-border bg-elevated/50 p-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="flex items-center gap-1.5 text-[11px] font-medium text-fg">
                <Link2 className="h-3 w-3 text-accent" /> Bidirectional cross-link
              </p>
              <p className="mt-0.5 text-[10px] text-fg-muted">
                A backlink is posted on both tickets so the source and escalated issue stay linked.
              </p>
            </div>
            <Toggle checked={crossLink} onChange={setCrossLink} label="Cross-link tickets" />
          </div>
          <div className="flex items-start justify-between gap-3 border-t border-border pt-2">
            <div>
              <p className="text-[11px] font-medium text-fg">Execute immediately</p>
              <p className="mt-0.5 text-[10px] text-fg-muted">
                Otherwise the escalation is queued as a DRAFT action awaiting approval.
              </p>
            </div>
            <Toggle checked={executeNow} onChange={setExecuteNow} label="Execute immediately" />
          </div>
        </div>

        {/* Cross-link preview */}
        <div className="rounded-lg border border-dashed border-border-strong bg-background/60 p-3">
          <p className="section-label mb-1.5 flex items-center gap-1.5">
            <Info className="h-3 w-3" /> Escalation preview
          </p>
          <div className="rounded-md border border-border bg-panel px-2.5 py-2">
            <p className="text-[11.5px] font-medium text-fg">{title || '(title required)'}</p>
            <p className="mt-0.5 font-mono text-[9.5px] text-fg-subtle">
              {labels.length} labels · {crossLink ? 'backlink enabled' : 'no backlink'} ·{' '}
              {executeNow ? 'executes now' : 'requires approval'}
            </p>
            {crossLink && issue && (
              <p className="mt-1.5 text-[10px] text-fg-muted">
                Backlink preview: <span className="font-mono text-accent">Linked to source #{issue.iid}</span> and{' '}
                <span className="font-mono text-accent">↔ new escalation</span>.
              </p>
            )}
          </div>
        </div>

        {error && (
          <p role="alert" className="rounded-md border border-danger/40 bg-danger/10 px-2.5 py-1.5 text-[11px] text-danger">
            {error}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-1.5">
          {labels.map((label) => (
            <Badge key={label} variant="outline" size="xs" className="font-mono">
              {label}
            </Badge>
          ))}
        </div>
      </form>
    </Dialog>
  );
};
