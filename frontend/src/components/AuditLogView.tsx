import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronRight, ScrollText } from 'lucide-react';
import { fetchAuditLogs } from '../api';
import { cn, formatDateTime } from '../lib/utils';
import { useAuth } from '../contexts/AuthContext';
import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  Input,
  Skeleton,
  Tabs,
} from './ui';
import { GoldenExamplesPanel } from './GoldenExamplesPanel';

export const AuditLogView: React.FC = () => {
  const { isAdmin } = useAuth();
  const [tab, setTab] = React.useState('audit');
  const [actor, setActor] = React.useState('');
  const [entity, setEntity] = React.useState('');
  const [event, setEvent] = React.useState('');
  const [expanded, setExpanded] = React.useState<string | undefined>();
  const [limit, setLimit] = React.useState(100);

  const auditQuery = useQuery({
    queryKey: ['audit', limit],
    queryFn: () => fetchAuditLogs({ limit }),
    refetchInterval: 15_000,
    enabled: tab === 'audit',
  });

  // Free-text filters are applied client-side as substring matches so typing
  // "reviewer" matches actors such as "user:reviewer" (the API filter is an
  // exact match and the inputs are labelled "Filter …").
  const data = React.useMemo(() => {
    const rows = auditQuery.data ?? [];
    const needle = (value: string) => value.trim().toLowerCase();
    const actorNeedle = needle(actor);
    const entityNeedle = needle(entity);
    const eventNeedle = needle(event);
    return rows.filter((entry) => {
      if (actorNeedle && !entry.actor.toLowerCase().includes(actorNeedle)) return false;
      if (entityNeedle && !entry.entity_type.toLowerCase().includes(entityNeedle)) return false;
      if (eventNeedle && !entry.event.toLowerCase().includes(eventNeedle)) return false;
      return true;
    });
  }, [auditQuery.data, actor, entity, event]);

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[1300px] space-y-6 p-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-fg-muted">Compliance</p>
            <h1 className="mt-1 flex items-center gap-2.5 text-2xl font-bold tracking-tight text-fg">
              <ScrollText className="h-6 w-6 text-accent" /> Audit Log &amp; Feedback Loop
            </h1>
            <p className="mt-1 text-xs text-fg-muted">
              Append-only audit log (DB trigger enforced) plus the golden examples captured from human edits.
            </p>
          </div>
          <Badge variant="outline" size="sm">immutable</Badge>
        </div>

        <section className="surface overflow-hidden">
          <Tabs
            ariaLabel="Audit sections"
            items={[
              { id: 'audit', label: 'Audit events' },
              { id: 'golden', label: 'Golden Examples', count: undefined },
            ]}
            value={tab}
            onChange={setTab}
          />

          {tab === 'audit' && (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-3.5 py-2.5">
                <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
                  <ScrollText className="h-3.5 w-3.5 text-accent" /> Event stream
                  <span className="font-mono text-[9.5px] font-normal tabular-nums text-fg-subtle">
                    {data.length} events
                  </span>
                </h3>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Input
                    value={actor}
                    onChange={(e) => setActor(e.target.value)}
                    placeholder="Filter actor…"
                    className="h-7 w-36 text-[11px]"
                    aria-label="Filter actor"
                  />
                  <Input
                    value={entity}
                    onChange={(e) => setEntity(e.target.value)}
                    placeholder="Filter entity type…"
                    className="h-7 w-40 text-[11px]"
                    aria-label="Filter entity type"
                  />
                  <Input
                    value={event}
                    onChange={(e) => setEvent(e.target.value)}
                    placeholder="Filter event…"
                    className="h-7 w-32 text-[11px]"
                    aria-label="Filter event"
                  />
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full min-w-[840px] text-left text-[11px]">
                  <thead className="table-head">
                    <tr>
                      <th className="w-8 px-2 py-1.5" aria-label="Expand" />
                      <th className="w-36 px-2 py-1.5 font-semibold">Timestamp</th>
                      <th className="w-44 px-2 py-1.5 font-semibold">Event</th>
                      <th className="w-32 px-2 py-1.5 font-semibold">Entity type</th>
                      <th className="px-2 py-1.5 font-semibold">Entity ID</th>
                      <th className="w-40 px-3.5 py-1.5 text-right font-semibold">Actor</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {auditQuery.isLoading &&
                      [0, 1, 2, 3].map((index) => (
                        <tr key={index}>
                          <td colSpan={6} className="px-3.5 py-2">
                            <Skeleton className="h-5 w-full" />
                          </td>
                        </tr>
                      ))}

                    {auditQuery.isError && (
                      <tr>
                        <td colSpan={6}>
                          <ErrorState title="Audit log unavailable" onRetry={() => void auditQuery.refetch()} />
                        </td>
                      </tr>
                    )}

                    {!auditQuery.isLoading && !auditQuery.isError && data.length === 0 && (
                      <tr>
                        <td colSpan={6}>
                          <EmptyState
                            icon={<ScrollText className="h-6 w-6" />}
                            title="No audit events match your filters"
                            description="Approve, reject, clone or edit an issue to generate immutable audit entries."
                          />
                        </td>
                      </tr>
                    )}

                    {data.map((entry) => {
                      const isExpanded = expanded === entry.id;
                      return (
                        <React.Fragment key={entry.id}>
                          <tr
                            className="row-hover cursor-pointer"
                            onClick={() => setExpanded((current) => (current === entry.id ? undefined : entry.id))}
                          >
                            <td className="px-2 py-1.5">
                              <button
                                type="button"
                                aria-expanded={isExpanded}
                                aria-label={`Toggle details for ${entry.event}`}
                                onClick={(clickEvent) => {
                                  clickEvent.stopPropagation();
                                  setExpanded((current) => (current === entry.id ? undefined : entry.id));
                                }}
                                className="grid h-5 w-5 place-items-center rounded text-fg-subtle transition-colors hover:bg-muted hover:text-fg"
                              >
                                <ChevronRight
                                  className={cn('h-3.5 w-3.5 transition-transform', isExpanded && 'rotate-90')}
                                />
                              </button>
                            </td>
                            <td className="whitespace-nowrap px-2 py-1.5 font-mono text-[9.5px] tabular-nums text-fg-subtle">
                              {formatDateTime(entry.created_at)}
                            </td>
                            <td className="px-2 py-1.5 font-medium text-fg">{entry.event}</td>
                            <td className="px-2 py-1.5">
                              <span className="inline-flex rounded border border-accent/30 bg-accent/10 px-1.5 py-[1px] font-mono text-[9.5px] text-accent">
                                {entry.entity_type}
                              </span>
                            </td>
                            <td className="max-w-[220px] truncate px-2 py-1.5 font-mono text-[9.5px] text-fg-subtle">
                              {entry.entity_id}
                            </td>
                            <td className="max-w-[160px] truncate px-3.5 py-1.5 text-right text-fg-muted">
                              {entry.actor}
                            </td>
                          </tr>
                          {isExpanded && (
                            <tr className="bg-background/50">
                              <td colSpan={6} className="px-3.5 pb-2">
                                <pre className="overflow-x-auto rounded-md border border-border bg-background p-2.5 font-mono text-[10px] leading-relaxed text-fg-muted">
                                  {JSON.stringify(entry.details, null, 2)}
                                </pre>
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {data.length >= limit && (
                <div className="border-t border-border px-3.5 py-2 text-center">
                  <Button variant="ghost" size="xs" onClick={() => setLimit((value) => value + 100)}>
                    Load more events
                  </Button>
                </div>
              )}
            </>
          )}

          {tab === 'golden' && (
            <div className="p-4">
              <GoldenExamplesPanel isAdmin={isAdmin} />
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
