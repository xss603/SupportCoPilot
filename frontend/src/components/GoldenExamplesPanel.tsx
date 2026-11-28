import React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Minus, Plus, Search, Sparkles, Trash2 } from 'lucide-react';
import { deleteGoldenExample, fetchGoldenExamples } from '../api';
import { formatDateTime } from '../lib/utils';
import { useToast } from '../contexts/ToastContext';
import {
  Badge,
  Button,
  EmptyState,
  Input,
  Skeleton,
} from './ui';

interface GoldenExamplesPanelProps {
  isAdmin: boolean;
}

export const GoldenExamplesPanel: React.FC<GoldenExamplesPanelProps> = ({ isAdmin }) => {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [filter, setFilter] = React.useState('');

  const goldenQuery = useQuery({
    queryKey: ['golden-examples'],
    queryFn: () => fetchGoldenExamples({ limit: 50 }),
    refetchInterval: 30_000,
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteGoldenExample(id),
    onSuccess: () => {
      toast('success', 'Golden example deleted');
      queryClient.invalidateQueries({ queryKey: ['golden-examples'] });
    },
    onError: (error: unknown) =>
      toast('error', 'Delete failed', error instanceof Error ? error.message : undefined),
  });

  const rows = (goldenQuery.data ?? []).filter((example) => {
    const needle = filter.trim().toLowerCase();
    if (!needle) return true;
    return `${example.issue_title} ${example.final_category} ${example.final_priority} ${example.edited_reply}`
      .toLowerCase()
      .includes(needle);
  });

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-xl text-[10.5px] text-fg-muted">
          Human edits captured by the feedback loop. {isAdmin ? 'You can prune examples;' : 'Admins can prune examples;'}{' '}
          every decision feeds the few-shot prompt context.
        </p>
        <div className="relative w-56">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3 w-3 -translate-y-1/2 text-fg-subtle" />
          <Input
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder="Filter golden examples…"
            className="h-7 pl-7 text-[11px]"
            aria-label="Filter golden examples"
          />
        </div>
      </div>

      <div className="space-y-2">
        {goldenQuery.isLoading && [0, 1, 2].map((index) => <Skeleton key={index} className="h-20 w-full" />)}

        {!goldenQuery.isLoading && rows.length === 0 && (
          <EmptyState
            icon={<Sparkles className="h-6 w-6" />}
            title="No golden examples yet"
            description="Approve a triage with an edited reply or overridden category/priority to capture the first example."
          />
        )}

        {rows.map((example) => (
          <div key={example.id} className="surface overflow-hidden">
            <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border bg-elevated/40 px-3 py-2">
              <div className="min-w-0">
                <p className="truncate text-[11.5px] font-medium text-fg">{example.issue_title}</p>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  <Badge variant="accent" size="xs">{example.final_category}</Badge>
                  <Badge variant="warning" size="xs" className="font-mono">{example.final_priority}</Badge>
                  {example.original_category && example.original_category !== example.final_category && (
                    <span className="font-mono text-[9.5px] text-fg-subtle">
                      {example.original_category} → {example.final_category}
                    </span>
                  )}
                  <span className="font-mono text-[9.5px] text-fg-subtle">by {example.created_by}</span>
                  <span className="font-mono text-[9.5px] text-fg-subtle">· {formatDateTime(example.created_at)}</span>
                </div>
              </div>
              <Button
                variant="ghost"
                size="xs"
                disabled={!isAdmin || deleteMutation.isPending}
                title={isAdmin ? 'Delete golden example' : 'Admin role required'}
                onClick={() => deleteMutation.mutate(example.id)}
              >
                <Trash2 className="h-3 w-3" /> Delete
              </Button>
            </div>

            <div className="grid gap-px bg-border md:grid-cols-2">
              <div className="bg-panel p-2.5">
                <p className="mb-1 flex items-center gap-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-fg-subtle">
                  <Minus className="h-2.5 w-2.5 text-danger" /> AI draft
                </p>
                <p className="line-clamp-3 whitespace-pre-wrap border-l-2 border-danger/40 pl-2 font-mono text-[10px] leading-relaxed text-fg-muted">
                  {example.original_reply || '(none)'}
                </p>
              </div>
              <div className="bg-panel p-2.5">
                <p className="mb-1 flex items-center gap-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-teal">
                  <Plus className="h-2.5 w-2.5" /> Human edit{' '}
                  {example.diff_summary ? <span className="text-fg-subtle">· {example.diff_summary}</span> : null}
                </p>
                <p className="line-clamp-3 whitespace-pre-wrap border-l-2 border-teal/50 pl-2 font-mono text-[10px] leading-relaxed text-fg">
                  {example.edited_reply}
                </p>
              </div>
            </div>

            {(example.final_labels.length > 0 || example.original_labels.length > 0) && (
              <div className="flex flex-wrap items-center gap-1 border-t border-border px-3 py-2">
                {example.final_labels.map((label) => (
                  <Badge key={label} variant="outline" size="xs" className="font-mono">
                    {label}
                  </Badge>
                ))}
                {example.original_labels.length > 0 && (
                  <span className="ml-auto font-mono text-[9.5px] text-fg-subtle">
                    labels: {example.original_labels.length} → {example.final_labels.length}
                  </span>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
};
