import React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  BookOpen,
  Database,
  ExternalLink,
  Globe,
  History,
  Play,
  RefreshCw,
  ScanSearch,
  Search,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import {
  fetchCrawlStatus,
  fetchKnowledgeChunks,
  queryRAGPlayground,
  triggerCrawl,
} from '../api';
import { cn, formatRelative, pct } from '../lib/utils';
import { SafeMarkdown } from '../lib/markdown';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  Field,
  Input,
  Select,
  Skeleton,
} from './ui';
import type { CrawlerSourceType, RAGPlaygroundResponse } from '../types';

const SOURCES: Array<{ id: CrawlerSourceType; label: string }> = [
  { id: 'documentation', label: 'Documentation' },
  { id: 'academy', label: 'Academy' },
  { id: 'runbooks', label: 'Runbooks' },
];

/** Retrieval score chip: teal above the 0.65 grounding threshold, amber below. */
const scoreChipClass = (score: number): string =>
  score >= 0.65 ? 'border-teal/40 bg-teal/10 text-teal' : 'border-warning/40 bg-warning/10 text-warning';

const statusTone = (status?: string): 'success' | 'danger' | 'info' =>
  status === 'completed' ? 'success' : status === 'failed' ? 'danger' : 'info';

export const KnowledgeExplorer: React.FC = () => {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { isAdmin } = useAuth();

  const [query, setQuery] = React.useState('502 bad gateway istio mtls ingress');
  const [topK, setTopK] = React.useState(5);
  const [sourceFilter, setSourceFilter] = React.useState('');
  const [playground, setPlayground] = React.useState<RAGPlaygroundResponse | null>(null);
  const [searching, setSearching] = React.useState(false);
  const [chunkSource, setChunkSource] = React.useState('');
  const [customUrl, setCustomUrl] = React.useState('');

  const crawlStatus = useQuery({
    queryKey: ['crawl-status'],
    queryFn: () => fetchCrawlStatus(8),
    refetchInterval: 10_000,
  });

  const chunks = useQuery({
    queryKey: ['chunks', chunkSource],
    queryFn: () => fetchKnowledgeChunks({ source_type: chunkSource || undefined, limit: 50 }),
    refetchInterval: 30_000,
  });

  const crawlMutation = useMutation({
    mutationFn: ({ source, url }: { source: CrawlerSourceType; url?: string }) => triggerCrawl(source, url),
    onSuccess: (result) => {
      toast('info', result.message || 'Crawl queued');
      // The crawl is asynchronous: refresh the run list now and again shortly
      // after, then refresh the indexed corpus once indexing has had time to land.
      void queryClient.invalidateQueries({ queryKey: ['crawl-status'] });
      window.setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: ['crawl-status'] });
        void queryClient.invalidateQueries({ queryKey: ['chunks'] });
      }, 2500);
      window.setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: ['chunks'] });
      }, 6000);
    },
    onError: (error: unknown) =>
      toast('error', 'Crawl rejected', error instanceof Error ? error.message : undefined),
  });

  const runPlayground = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!query.trim()) return;
    setSearching(true);
    try {
      const result = await queryRAGPlayground(query.trim(), topK, sourceFilter || undefined);
      setPlayground(result);
    } catch (error) {
      toast('error', 'RAG query failed', error instanceof Error ? error.message : undefined);
      setPlayground(null);
    } finally {
      setSearching(false);
    }
  };

  const latestRun = crawlStatus.data?.[0];
  const abstained = playground?.abstained || (playground ? playground.max_score < 0.65 : false);

  // Refresh the corpus browser as soon as a crawl finishes indexing.
  const previousCrawlStatus = React.useRef<string | undefined>();
  React.useEffect(() => {
    const status = latestRun?.status;
    if (status === 'completed' && previousCrawlStatus.current !== 'completed') {
      void queryClient.invalidateQueries({ queryKey: ['chunks'] });
    }
    previousCrawlStatus.current = status;
  }, [latestRun?.status, queryClient]);

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[1300px] space-y-6 p-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-fg-muted">Knowledge Base</p>
            <h1 className="mt-1 flex items-center gap-2.5 text-2xl font-bold tracking-tight text-fg">
              <BookOpen className="h-6 w-6 text-accent" />
              Documentation & Academy Knowledge Explorer
            </h1>
            <p className="mt-1 text-xs text-fg-muted">
              Hybrid pgvector + BM25 retrieval with strict citation grounding, crawler health and the indexed corpus.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {SOURCES.map((source) => (
              <Button
                key={source.id}
                variant="secondary"
                size="sm"
                disabled={crawlMutation.isPending || !isAdmin}
                title={isAdmin ? `Crawl ${source.label}` : 'Admin role required'}
                onClick={() => crawlMutation.mutate({ source: source.id })}
              >
                <RefreshCw className={cn('h-3.5 w-3.5', crawlMutation.isPending && 'animate-spin')} />
                Crawl {source.label}
              </Button>
            ))}
          </div>
        </div>

        {!isAdmin && (
          <p className="flex items-center gap-1.5 rounded-lg border border-warning/30 bg-warning/[0.08] px-3 py-2 text-[10.5px] text-warning">
            <ShieldAlert className="h-3.5 w-3.5" />
            Crawler writes are admin-only (RBAC). You are signed in as a reviewer — crawl controls are disabled.
          </p>
        )}

        {/* Crawler status — always visible */}
        <section className="surface overflow-hidden">
          <div className="surface-header">
            <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
              <Database className="h-3.5 w-3.5 text-accent" /> Crawler sync status
            </h3>
            <div className="flex items-center gap-1.5">
              <Badge variant={statusTone(latestRun?.status)} size="xs" dot>
                {latestRun ? latestRun.status : 'idle'}
              </Badge>
              <Button variant="ghost" size="xs" onClick={() => void crawlStatus.refetch()}>
                <RefreshCw className="h-2.5 w-2.5" /> Refresh
              </Button>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-[10.5px]">
              <thead className="table-head">
                <tr>
                  <th className="px-3.5 py-1.5 font-semibold">Source</th>
                  <th className="px-3 py-1.5 font-semibold">Base URL</th>
                  <th className="px-3 py-1.5 text-right font-semibold">Pages</th>
                  <th className="px-3 py-1.5 text-right font-semibold">Chunks</th>
                  <th className="px-3 py-1.5 font-semibold">Status</th>
                  <th className="px-3.5 py-1.5 font-semibold">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {(crawlStatus.data ?? []).map((run) => (
                  <tr key={run.id} className="row-hover">
                    <td className="px-3.5 py-1.5 font-medium capitalize text-fg">{run.source}</td>
                    <td className="max-w-[320px] truncate px-3 py-1.5 font-mono text-fg-muted">{run.base_url}</td>
                    <td className="px-3 py-1.5 text-right font-mono tabular-nums text-fg-muted">{run.pages_crawled}</td>
                    <td className="px-3 py-1.5 text-right font-mono tabular-nums text-fg-muted">
                      {run.chunks_indexed}
                    </td>
                    <td className="px-3 py-1.5">
                      <Badge variant={statusTone(run.status)} size="xs">
                        {run.status}
                      </Badge>
                    </td>
                    <td className="px-3.5 py-1.5 font-mono text-[9.5px] text-fg-subtle">
                      {formatRelative(run.started_at)}
                    </td>
                  </tr>
                ))}
                {crawlStatus.isLoading && (
                  <tr>
                    <td colSpan={6} className="px-3.5 py-3">
                      <Skeleton className="h-5 w-full" />
                    </td>
                  </tr>
                )}
                {!crawlStatus.isLoading && (crawlStatus.data ?? []).length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-3.5 py-4 text-center text-fg-subtle">
                      No crawler sync runs recorded yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Playground */}
        <section className="surface">
          <div className="surface-header">
            <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
              <Sparkles className="h-3.5 w-3.5 text-accent" /> Live RAG Retrieval Playground
            </h3>
            <span className="font-mono text-[10px] text-fg-subtle">
              abstain threshold 0.65 {playground ? `· max ${pct(playground.max_score)}` : ''}
            </span>
          </div>
          <div className="space-y-3 p-3.5">
            <form
              onSubmit={runPlayground}
              className="rounded-lg border border-border bg-elevated/40 p-3"
            >
              <div className="flex flex-wrap items-end gap-2">
                <div className="relative min-w-[240px] flex-1">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-fg-subtle" />
                  <Input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="Enter search phrase — issue problem statement or question…"
                    aria-label="RAG query"
                    className="h-8 pl-8 font-mono text-[11px]"
                  />
                </div>
                <Field label="Source" htmlFor="rag-source" className="w-36">
                  <Select
                    id="rag-source"
                    value={sourceFilter}
                    onChange={(event) => setSourceFilter(event.target.value)}
                    className="h-8 text-[11px]"
                  >
                    <option value="">All sources</option>
                    <option value="runbooks">Runbooks</option>
                    <option value="documentation">Documentation</option>
                    <option value="academy">Academy</option>
                  </Select>
                </Field>
                <Field label="Top K" htmlFor="rag-topk" className="w-20">
                  <Input
                    id="rag-topk"
                    type="number"
                    min={1}
                    max={20}
                    value={topK}
                    onChange={(event) => setTopK(Number(event.target.value) || 5)}
                    className="h-8 font-mono text-[11px]"
                  />
                </Field>
                <Button variant="primary" size="sm" type="submit" loading={searching} className="h-8">
                  <Play className="h-3.5 w-3.5" /> Run Query
                </Button>
              </div>
            </form>

            {abstained && (
              <div className="rounded-lg border border-danger/40 bg-danger/10 p-3">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-danger">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Retrieval abstained — insufficient grounded context (max score {pct(playground?.max_score ?? 0)})
                </div>
                <p className="mt-1 text-[10.5px] leading-snug text-fg-muted">
                  Below the 0.65 grounding threshold the copilot refuses to answer instead of inventing content.
                  Repeated low-confidence queries become Docs Drift clusters.
                </p>
              </div>
            )}

            {!playground && !searching && (
              <EmptyState
                icon={<ScanSearch className="h-6 w-6" />}
                title="Submit a query to inspect the hybrid ranking"
                description="Results are grounded to chunk URLs from the indexed Documentation & Academy corpus."
              />
            )}

            {playground && playground.results.length > 0 && (
              <ol className="overflow-hidden rounded-lg border border-border bg-panel">
                {playground.results.map((result, index) => (
                  <li
                    key={`${result.source_url}-${index}`}
                    className={cn('px-3 py-2.5', index > 0 && 'border-t border-border/70')}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="grid h-5 w-5 shrink-0 place-items-center rounded border border-border bg-muted font-mono text-[9.5px] tabular-nums text-fg-muted">
                        {index + 1}
                      </span>
                      <a
                        href={result.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="flex min-w-0 items-center gap-1 text-[11.5px] font-medium text-accent hover:underline"
                      >
                        <span className="truncate">{result.title}</span>
                        <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                      </a>
                      {result.section_header && (
                        <span className="font-mono text-[9.5px] text-fg-subtle">› {result.section_header}</span>
                      )}
                      <div className="ml-auto flex items-center gap-1.5">
                        <span className="rounded border border-border bg-muted px-1.5 py-[1px] font-mono text-[9.5px] uppercase text-fg-muted">
                          {result.source_type}
                        </span>
                        <span
                          className={cn(
                            'rounded border px-1.5 py-[1px] font-mono text-[9.5px] font-semibold tabular-nums',
                            scoreChipClass(result.similarity_score)
                          )}
                        >
                          {pct(result.similarity_score)}
                        </span>
                      </div>
                    </div>
                    <SafeMarkdown compact className="mt-1.5 max-h-40 overflow-y-auto text-fg-muted">
                      {result.content}
                    </SafeMarkdown>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </section>

        {/* Corpus browser */}
        <section className="surface">
          <div className="surface-header">
            <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
              <Database className="h-3.5 w-3.5 text-accent" /> Indexed corpus / chunk browser
              <Badge variant="outline" size="xs">{chunks.data?.length ?? 0} chunks</Badge>
            </h3>
            <div className="flex items-center gap-1.5">
              <Select
                aria-label="Filter chunks by source"
                value={chunkSource}
                onChange={(event) => setChunkSource(event.target.value)}
                className="h-6 w-36 py-0 text-[10.5px]"
              >
                <option value="">All sources</option>
                <option value="runbooks">Runbooks</option>
                <option value="documentation">Documentation</option>
                <option value="academy">Academy</option>
              </Select>
              <Button variant="ghost" size="xs" onClick={() => void chunks.refetch()}>
                <RefreshCw className="h-2.5 w-2.5" />
              </Button>
            </div>
          </div>
          <div className="p-3.5">
            {chunks.isLoading && (
              <div className="space-y-1.5">
                {[0, 1, 2].map((index) => (
                  <Skeleton key={index} className="h-12 w-full" />
                ))}
              </div>
            )}
            {chunks.isError && <ErrorState title="Chunk index unavailable" onRetry={() => void chunks.refetch()} />}
            {!chunks.isLoading && (chunks.data ?? []).length === 0 && (
              <EmptyState
                icon={<Database className="h-6 w-6" />}
                title="No indexed chunks"
                description="Run a Documentation or Academy crawl to build the searchable corpus."
              />
            )}
            {(chunks.data ?? []).length > 0 && (
              <div className="overflow-hidden rounded-lg border border-border bg-panel">
                {(chunks.data ?? []).map((chunk, index) => (
                  <div
                    key={chunk.id}
                    className={cn('row-hover px-3 py-2', index > 0 && 'border-t border-border/70')}
                  >
                    <div className="flex items-center gap-2">
                      <span className="shrink-0 rounded border border-border bg-muted px-1.5 py-[1px] font-mono text-[9px] uppercase text-fg-muted">
                        {chunk.source_type}
                      </span>
                      <a
                        href={chunk.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="min-w-0 flex-1 truncate text-[11px] font-medium text-fg hover:text-accent"
                      >
                        {chunk.title}
                        {chunk.section_header ? ` › ${chunk.section_header}` : ''}
                      </a>
                      {chunk.created_at && (
                        <span className="shrink-0 font-mono text-[9px] text-fg-subtle">
                          {formatRelative(chunk.created_at)}
                        </span>
                      )}
                    </div>
                    <p className="mt-1 line-clamp-2 font-mono text-[10px] leading-snug text-fg-muted">
                      {chunk.content_preview}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Custom URL crawl (admin only) */}
        <section className="surface">
          <div className="surface-header">
            <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
              <Globe className="h-3.5 w-3.5 text-info" /> Crawl a specific URL
            </h3>
            <Badge variant={isAdmin ? 'success' : 'warning'} size="xs">
              {isAdmin ? 'admin' : 'reviewer — read only'}
            </Badge>
          </div>
          <div className="flex flex-wrap items-end gap-2 p-3.5">
            <Field label="Allowlisted URL" htmlFor="crawl-url" className="min-w-[260px] flex-1">
              <Input
                id="crawl-url"
                value={customUrl}
                onChange={(event) => setCustomUrl(event.target.value)}
                placeholder="https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/10"
                disabled={!isAdmin}
                className="h-8 font-mono text-[11px]"
              />
            </Field>
            <Button
              variant="primary"
              size="sm"
              loading={crawlMutation.isPending}
              disabled={!isAdmin || !customUrl.trim()}
              onClick={() => crawlMutation.mutate({ source: 'documentation', url: customUrl.trim() })}
              className="h-8"
            >
              <Globe className="h-3.5 w-3.5" /> Start Crawl
            </Button>
            <p className="flex w-full items-center gap-1.5 text-[10px] text-fg-subtle">
              <ShieldAlert className="h-3 w-3" />
              SSRF guard: scheme + domain allowlist, DNS/private-IP blocking, redirect-hop validation. Blocks
              169.254.169.254 and internal metadata endpoints.
            </p>
          </div>
        </section>

        <p className="flex items-center gap-1.5 pb-2 text-[10px] text-fg-subtle">
          <History className="h-3 w-3" /> Index refreshed automatically after every completed crawl.
        </p>
      </div>
    </div>
  );
};
