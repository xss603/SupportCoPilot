import React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowUpRight,
  Copy,
  Download,
  FileWarning,
  Layers,
  Radar,
  Sparkles,
  TrendingDown,
} from 'lucide-react';
import { fetchDocsDriftClusters, generateDocDraft } from '../api';
import { cn, downloadText, pct } from '../lib/utils';
import { SafeMarkdown } from '../lib/markdown';
import { useToast } from '../contexts/ToastContext';
import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  Skeleton,
} from './ui';
import type { DocsDriftCluster } from '../types';

interface DocsDriftRadarProps {
  onOpenIssue: (issueId: string) => void;
}

const STATUSES = ['', 'open', 'draft_generated', 'resolved', 'dismissed'];

const statusVariant = (status: DocsDriftCluster['status']): 'warning' | 'accent' | 'success' | 'neutral' =>
  status === 'open'
    ? 'warning'
    : status === 'draft_generated'
      ? 'accent'
      : status === 'resolved'
        ? 'success'
        : 'neutral';

export const DocsDriftRadar: React.FC<DocsDriftRadarProps> = ({ onOpenIssue }) => {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [filter, setFilter] = React.useState('');
  const [selectedId, setSelectedId] = React.useState<string | undefined>();
  // Drafts are markdown destined for a Docs PR / Academy guide, so review the
  // raw markdown first and switch to rendered preview on demand.
  const [preview, setPreview] = React.useState(false);

  const driftQuery = useQuery({
    queryKey: ['drift', filter],
    queryFn: () => fetchDocsDriftClusters(filter || undefined),
    refetchInterval: 20_000,
  });

  const generate = useMutation({
    mutationFn: (clusterId: string) => generateDocDraft(clusterId),
    onSuccess: () => {
      toast('success', 'Documentation draft generated');
      queryClient.invalidateQueries({ queryKey: ['drift'] });
    },
    onError: (error: unknown) =>
      toast('error', 'Draft generation failed', error instanceof Error ? error.message : undefined),
  });

  const data = driftQuery.data ?? [];
  const selected = data.find((cluster) => cluster.id === selectedId) ?? data[0];

  return (
    <div className="flex h-full">
      <div className="flex w-[400px] shrink-0 flex-col border-r border-border bg-background/40">
        <div className="border-b border-border bg-panel/60 p-3">
          <div className="flex items-center gap-1.5">
            <Radar className="h-4 w-4 text-pink" />
            <h1 className="text-sm font-semibold tracking-tight text-fg">Docs Drift Radar</h1>
            <Badge variant="warning" size="xs" className="ml-auto font-mono tabular-nums">{data.length}</Badge>
          </div>
          <p className="mt-1 text-[10.5px] leading-snug text-fg-muted">
            Issues the knowledge base could not answer confidently (&lt; 0.65), clustered by embedding similarity.
          </p>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {STATUSES.map((status) => (
              <button
                key={status || 'all'}
                type="button"
                onClick={() => setFilter(status)}
                aria-pressed={filter === status}
                className={cn(
                  'rounded-full px-2.5 py-0.5 text-[11px] font-semibold capitalize transition-all',
                  filter === status
                    ? 'bg-accent text-white shadow-sm'
                    : 'bg-muted/60 text-fg-muted hover:bg-muted hover:text-fg'
                )}
              >
                {status ? status.replace('_', ' ') : 'all'}
              </button>
            ))}
          </div>
        </div>

        <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto p-2.5">
          {driftQuery.isLoading && [0, 1, 2].map((index) => <Skeleton key={index} className="h-20 w-full" />)}

          {driftQuery.isError && (
            <ErrorState
              title="Docs Drift Radar unavailable"
              message="GET /api/v1/knowledge/drift failed. Retry once the API is reachable."
              onRetry={() => void driftQuery.refetch()}
            />
          )}

          {!driftQuery.isLoading && !driftQuery.isError && data.length === 0 && (
            <EmptyState
              icon={<FileWarning className="h-6 w-6" />}
              title="No documentation gaps"
              description="Every recent question was answered above the 0.65 grounding threshold. Nothing to draft."
            />
          )}

          {data.map((cluster) => {
            const active = selected?.id === cluster.id;
            return (
              <button
                key={cluster.id}
                type="button"
                onClick={() => setSelectedId(cluster.id)}
                className={cn(
                  'w-full rounded-lg border border-l-2 p-2.5 text-left transition-colors',
                  active
                    ? 'border-pink/40 border-l-pink bg-pink/[0.07]'
                    : 'border-border border-l-pink/40 bg-panel hover:border-border-strong hover:border-l-pink'
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="text-[11.5px] font-semibold leading-snug text-fg">{cluster.cluster_label}</span>
                  <Badge variant={statusVariant(cluster.status)} size="xs">
                    {cluster.status.replace('_', ' ')}
                  </Badge>
                </div>
                <p className="mt-1 line-clamp-2 text-[10.5px] leading-snug text-fg-muted">{cluster.topic_summary}</p>
                <div className="mt-2 flex items-center gap-2 font-mono text-[9.5px] text-fg-subtle">
                  <span className="flex items-center gap-1">
                    <Layers className="h-2.5 w-2.5" /> {cluster.issue_count} issues
                  </span>
                  <span className="flex items-center gap-1 tabular-nums">
                    <TrendingDown className="h-2.5 w-2.5" /> {pct(cluster.avg_confidence)} conf
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      <div className="min-w-0 flex-1 overflow-y-auto p-5">
        {!selected ? (
          <EmptyState
            icon={<Radar className="h-7 w-7" />}
            title="Select a drift cluster"
            description="Review the grouped low-confidence tickets and generate an Academy guide or Docs PR draft."
          />
        ) : (
          <div className="mx-auto max-w-3xl space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="section-label mb-1">Documentation gap</p>
                <h2 className="flex items-center gap-2 text-base font-semibold tracking-tight text-fg">
                  {selected.cluster_label}
                  <Badge variant="warning" size="xs">{selected.issue_count} issues</Badge>
                </h2>
                <p className="mt-0.5 text-[11.5px] text-fg-muted">{selected.topic_summary}</p>
              </div>
              <Button
                variant="primary"
                size="sm"
                loading={generate.isPending}
                onClick={() => generate.mutate(selected.id)}
              >
                <Sparkles className="h-3.5 w-3.5" />
                {selected.generated_doc_draft ? 'Regenerate Draft' : 'Generate Doc Draft'}
              </Button>
            </div>

            <div className="grid grid-cols-3 gap-px overflow-hidden rounded-lg border border-border bg-border">
              <div className="bg-panel px-3 py-2">
                <div className="section-label">Avg confidence</div>
                <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-warning">
                  {pct(selected.avg_confidence)}
                </div>
              </div>
              <div className="bg-panel px-3 py-2">
                <div className="section-label">Threshold</div>
                <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-fg-muted">0.65</div>
              </div>
              <div className="bg-panel px-3 py-2">
                <div className="section-label">Sample tickets</div>
                <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-fg">
                  {selected.sample_issue_ids.length}
                </div>
              </div>
            </div>

            {selected.sample_issue_ids.length > 0 && (
              <section className="surface">
                <div className="surface-header">
                  <h3 className="section-label">Contributing tickets</h3>
                  <span className="font-mono text-[9.5px] text-fg-subtle">
                    {selected.sample_issue_ids.length} linked
                  </span>
                </div>
                <div className="flex flex-wrap gap-1 p-3">
                  {selected.sample_issue_ids.map((issueId) => (
                    <button
                      key={issueId}
                      type="button"
                      onClick={() => onOpenIssue(issueId)}
                      className="flex items-center gap-1 rounded border border-border bg-elevated px-2 py-1 font-mono text-[10px] text-fg-muted transition-colors hover:border-pink/40 hover:text-pink"
                    >
                      {issueId.slice(0, 8)} <ArrowUpRight className="h-2.5 w-2.5" />
                    </button>
                  ))}
                </div>
              </section>
            )}

            {selected.generated_doc_draft ? (
              <section className="surface overflow-hidden">
                <div className="surface-header">
                  <h3 className="flex min-w-0 items-center gap-2 text-[11.5px] font-semibold text-fg">
                    <FileWarning className="h-3.5 w-3.5 shrink-0 text-pink" />
                    <span className="truncate">{selected.generated_doc_title || 'Untitled draft'}</span>
                  </h3>
                  <div className="flex shrink-0 items-center gap-1">
                    <Button variant="ghost" size="xs" onClick={() => setPreview((value) => !value)}>
                      {preview ? 'Raw Markdown' : 'Preview'}
                    </Button>
                    <Button
                      variant="ghost"
                      size="xs"
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(selected.generated_doc_draft || '');
                          toast('info', 'Draft copied');
                        } catch {
                          toast('error', 'Clipboard unavailable in this browser');
                        }
                      }}
                    >
                      <Copy className="h-2.5 w-2.5" /> Copy
                    </Button>
                    <Button
                      variant="ghost"
                      size="xs"
                      onClick={() =>
                        downloadText(
                          `${(selected.generated_doc_title || 'academy-draft').replace(/\s+/g, '-').toLowerCase()}.md`,
                          selected.generated_doc_draft || ''
                        )
                      }
                    >
                      <Download className="h-2.5 w-2.5" /> Download
                    </Button>
                  </div>
                </div>
                {preview ? (
                  <div className="max-h-[60vh] overflow-y-auto p-4">
                    <SafeMarkdown>{selected.generated_doc_draft}</SafeMarkdown>
                  </div>
                ) : (
                  <pre className="max-h-[60vh] overflow-auto bg-background p-4 font-mono text-[10.5px] leading-relaxed text-fg-muted">
                    {selected.generated_doc_draft}
                  </pre>
                )}
              </section>
            ) : (
              <div className="rounded-lg border border-dashed border-border-strong bg-panel/40 p-10 text-center">
                <Sparkles className="mx-auto h-6 w-6 text-fg-subtle" />
                <p className="mt-2 text-xs font-medium text-fg">No draft yet</p>
                <p className="mx-auto mt-1 max-w-md text-[11px] text-fg-muted">
                  Generate an Academy guide or Docs PR from the resolved ticket threads in this cluster. The draft
                  cites the same chunk URLs used by triage.
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
