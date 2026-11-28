import React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  GitFork,
  ListChecks,
  Minus,
  Plus,
  RotateCcw,
  Save,
  Search,
  ShieldCheck,
  Sliders,
  Sparkles,
  Timer,
  Trash2,
} from 'lucide-react';
import { deleteGoldenExample, fetchGoldenExamples, fetchRules, updateRules } from '../api';
import { cn, formatDateTime } from '../lib/utils';
import {
  Badge,
  Button,
  EmptyState,
  Field,
  Input,
  Label,
  Select,
  Slider,
  Skeleton,
  Toggle,
} from './ui';
import type { IssueCategory, PlatformRulesConfig, PriorityLevel, RoutingRule, SLAPolicy } from '../types';

interface SettingsViewProps {
  isAdmin: boolean;
  onNotify: (kind: 'success' | 'error' | 'info' | 'warning', message: string, description?: string) => void;
}

const CATEGORIES: IssueCategory[] = ['bug', 'feature_request', 'configuration', 'access_iam', 'outage', 'other'];
const PRIORITIES: PriorityLevel[] = ['P1', 'P2', 'P3', 'P4'];

/** Explicit per-priority stripe for the SLA policy cards. */
const SLA_STRIPE: Record<PriorityLevel, string> = {
  P1: 'border-l-danger',
  P2: 'border-l-warning',
  P3: 'border-l-info',
  P4: 'border-l-teal',
};

const DEFAULT_POLICY = (priority: PriorityLevel): SLAPolicy => ({
  priority,
  target_response_minutes: priority === 'P1' ? 15 : priority === 'P2' ? 60 : priority === 'P3' ? 480 : 1440,
  target_resolution_minutes: priority === 'P1' ? 240 : priority === 'P2' ? 480 : priority === 'P3' ? 1440 : 4320,
  warning_threshold_pct: 80,
  notify_slack: true,
  notify_gitlab_mention: priority === 'P1',
  escalation_mentions: [],
});

const DEFAULT_RULE = (): RoutingRule => ({
  name: 'New routing rule',
  category: 'bug',
  component: null,
  priority: null,
  target_project_id: 0,
  target_project_name: '',
  auto_labels: [],
  is_active: true,
  priority_order: 10,
});

export const SettingsView: React.FC<SettingsViewProps> = ({ isAdmin, onNotify }) => {
  const queryClient = useQueryClient();
  const rulesQuery = useQuery({
    queryKey: ['rules'],
    queryFn: fetchRules,
    staleTime: Infinity,
    retry: 0,
  });

  const [form, setForm] = React.useState<PlatformRulesConfig | null>(null);
  const [baseline, setBaseline] = React.useState<string>('');

  // Golden examples (feedback loop) viewer — admin-gated delete.
  const [goldenFilter, setGoldenFilter] = React.useState('');
  const goldenQuery = useQuery({
    queryKey: ['golden-examples'],
    queryFn: () => fetchGoldenExamples({ limit: 50 }),
    refetchInterval: 30_000,
  });
  const deleteGoldenMutation = useMutation({
    mutationFn: (exampleId: string) => deleteGoldenExample(exampleId),
    onSuccess: () => {
      onNotify('success', 'Golden example deleted');
      queryClient.invalidateQueries({ queryKey: ['golden-examples'] });
    },
    onError: (error: unknown) =>
      onNotify('error', 'Delete failed', error instanceof Error ? error.message : undefined),
  });
  const goldenRows = (goldenQuery.data ?? []).filter((example) => {
    const needle = goldenFilter.trim().toLowerCase();
    if (!needle) return true;
    return `${example.issue_title} ${example.final_category} ${example.final_priority} ${example.edited_reply}`
      .toLowerCase()
      .includes(needle);
  });

  React.useEffect(() => {
    if (rulesQuery.data) {
      setForm(rulesQuery.data);
      setBaseline(JSON.stringify(rulesQuery.data));
    }
  }, [rulesQuery.data]);

  const saveMutation = useMutation({
    mutationFn: (payload: PlatformRulesConfig) => updateRules(payload),
    onSuccess: (saved) => {
      setForm(saved);
      setBaseline(JSON.stringify(saved));
      queryClient.setQueryData(['rules'], saved);
      onNotify('success', 'Rules & guardrails saved', 'Thresholds, SLA policies and routing matrix persisted.');
    },
    onError: (error: unknown) =>
      onNotify('error', 'Save failed', error instanceof Error ? error.message : undefined),
  });

  const dirty = Boolean(form) && JSON.stringify(form) !== baseline;
  const readOnly = !isAdmin;

  const patch = (partial: Partial<PlatformRulesConfig>) =>
    setForm((current) => (current ? { ...current, ...partial } : current));

  const patchPolicy = (index: number, partial: Partial<SLAPolicy>) =>
    setForm((current) => {
      if (!current) return current;
      const next = [...current.sla_policies];
      next[index] = { ...next[index], ...partial };
      return { ...current, sla_policies: next };
    });

  const patchRule = (index: number, partial: Partial<RoutingRule>) =>
    setForm((current) => {
      if (!current) return current;
      const next = [...current.routing_rules];
      next[index] = { ...next[index], ...partial };
      return { ...current, routing_rules: next };
    });

  if (rulesQuery.isLoading) {
    return (
      <div className="h-full overflow-y-auto p-5">
        <div className="mx-auto max-w-4xl space-y-3">
          <Skeleton className="h-10 w-64" />
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-52 w-full" />
        </div>
      </div>
    );
  }

  if (rulesQuery.isError || !form) {
    return (
      <div className="h-full overflow-y-auto p-5">
        <div className="mx-auto max-w-4xl">
          <div className="surface">
            <EmptyState
              icon={<AlertTriangle className="h-6 w-6" />}
              title="Rules service unavailable"
              description="GET /api/v1/rules failed. The M2 backend wiring may not be deployed yet."
              action={
                <Button variant="secondary" size="sm" onClick={() => void rulesQuery.refetch()}>
                  Retry
                </Button>
              }
            />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-4xl space-y-6 p-6">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-fg-muted">Guardrails</p>
              <h1 className="mt-1 flex items-center gap-2.5 text-2xl font-bold tracking-tight text-fg">
                <ShieldCheck className="h-6 w-6 text-accent" /> Rules, SLAs &amp; Routing
              </h1>
              <p className="mt-1 text-xs text-fg-muted">
                Confidence gates, P1–P4 SLA policies and the category-to-project escalation matrix.
              </p>
            </div>
            <div className="flex items-center gap-1.5">
              {dirty && <Badge variant="warning" size="xs">unsaved changes</Badge>}
              <Badge variant={readOnly ? 'neutral' : 'success'} size="xs">
                {readOnly ? 'reviewer — read only' : 'admin'}
              </Badge>
            </div>
          </div>

          {readOnly && (
            <p className="flex items-center gap-1.5 rounded-lg border border-warning/30 bg-warning/[0.08] px-3 py-2 text-[10.5px] text-warning">
              <AlertTriangle className="h-3.5 w-3.5" />
              Rule writes require the admin role (RBAC: reviewer is read-only).
            </p>
          )}

          {/* Thresholds */}
          <section className="surface">
            <div className="surface-header">
              <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
                <Sliders className="h-3.5 w-3.5 text-accent" /> Confidence gates &amp; execution
              </h3>
              <span className="font-mono text-[10px] text-fg-subtle">PUT /api/v1/rules</span>
            </div>
            <div className="space-y-4 p-3.5">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <Label htmlFor="auto-pilot-threshold">Auto-pilot confidence threshold</Label>
                  <span className="rounded border border-accent/30 bg-accent/10 px-1.5 py-[1px] font-mono text-[10.5px] tabular-nums text-accent">
                    {form.auto_pilot_confidence_threshold.toFixed(2)}
                  </span>
                </div>
                <Slider
                  id="auto-pilot-threshold"
                  min={0.5}
                  max={1}
                  step={0.05}
                  disabled={readOnly}
                  value={form.auto_pilot_confidence_threshold}
                  onChange={(event) => patch({ auto_pilot_confidence_threshold: Number(event.target.value) })}
                />
                <p className="mt-1 text-[10px] text-fg-subtle">
                  ≥ threshold may auto-apply labels; below it, triage lands in the Co-Pilot review queue.
                </p>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor="duplicate-threshold">Duplicate similarity threshold</Label>
                    <span className="rounded border border-pink/30 bg-pink/10 px-1.5 py-[1px] font-mono text-[10.5px] tabular-nums text-pink">
                      {form.duplicate_similarity_threshold.toFixed(2)}
                    </span>
                  </div>
                  <Slider
                    id="duplicate-threshold"
                    min={0.5}
                    max={0.99}
                    step={0.01}
                    disabled={readOnly}
                    value={form.duplicate_similarity_threshold}
                    onChange={(event) => patch({ duplicate_similarity_threshold: Number(event.target.value) })}
                  />
                </div>
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor="rag-threshold">RAG grounding / abstain threshold</Label>
                    <span className="rounded border border-teal/30 bg-teal/10 px-1.5 py-[1px] font-mono text-[10.5px] tabular-nums text-teal">
                      {form.rag_min_confidence.toFixed(2)}
                    </span>
                  </div>
                  <Slider
                    id="rag-threshold"
                    min={0.3}
                    max={0.95}
                    step={0.05}
                    disabled={readOnly}
                    value={form.rag_min_confidence}
                    onChange={(event) => patch({ rag_min_confidence: Number(event.target.value) })}
                  />
                </div>
              </div>

              <div className="flex items-start justify-between gap-3 rounded-lg border border-border bg-elevated/50 p-3">
                <div>
                  <p className="text-[11.5px] font-medium text-fg">Auto-pilot direct execution</p>
                  <p className="mt-0.5 text-[10.5px] text-fg-muted">
                    When disabled (recommended), every public comment, label change and escalation requires human
                    approval.
                  </p>
                </div>
                <Toggle
                  checked={form.enable_auto_execution}
                  onChange={(value) => patch({ enable_auto_execution: value })}
                  disabled={readOnly}
                  label="Enable auto-pilot execution"
                />
              </div>
            </div>
          </section>

          {/* SLA policies */}
          <section className="surface">
            <div className="surface-header">
              <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
                <Timer className="h-3.5 w-3.5 text-accent" /> P1–P4 SLA policies
              </h3>
              <Button
                variant="ghost"
                size="xs"
                disabled={readOnly}
                onClick={() =>
                  patch({
                    sla_policies: [
                      ...form.sla_policies,
                      DEFAULT_POLICY(PRIORITIES.find((p) => !form.sla_policies.some((policy) => policy.priority === p)) ?? 'P4'),
                    ],
                  })
                }
              >
                <Plus className="h-3 w-3" /> Add policy
              </Button>
            </div>
            <div className="space-y-2 p-3.5">
              {form.sla_policies.length === 0 && (
                <p className="text-[11px] text-fg-subtle">No SLA policies configured.</p>
              )}
              {form.sla_policies.map((policy, index) => (
                <div
                  key={`${policy.priority}-${index}`}
                  className={cn(
                    'rounded-lg border border-l-2 border-border bg-elevated/40 p-3',
                    SLA_STRIPE[policy.priority]
                  )}
                >
                  <div className="mb-2 flex items-center gap-2">
                    <span className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[9.5px] font-semibold text-fg">
                      {policy.priority}
                    </span>
                    <span className="text-[10.5px] text-fg-muted">
                      response {policy.target_response_minutes}m · resolution {policy.target_resolution_minutes}m
                    </span>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="ml-auto"
                      disabled={readOnly}
                      aria-label={`Remove ${policy.priority} policy`}
                      onClick={() => patch({ sla_policies: form.sla_policies.filter((_, i) => i !== index) })}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                  <div className="flex flex-wrap items-end gap-2">
                    <div className="w-20">
                      <Label htmlFor={`sla-priority-${index}`}>Priority</Label>
                      <Select
                        id={`sla-priority-${index}`}
                        value={policy.priority}
                        disabled={readOnly}
                        onChange={(event) => patchPolicy(index, { priority: event.target.value as PriorityLevel })}
                        className="h-8 text-[11px]"
                      >
                        {PRIORITIES.map((priority) => (
                          <option key={priority} value={priority}>
                            {priority}
                          </option>
                        ))}
                      </Select>
                    </div>
                    <div className="w-36">
                      <Label htmlFor={`sla-response-${index}`}>{policy.priority} Target response (minutes)</Label>
                      <Input
                        id={`sla-response-${index}`}
                        type="number"
                        min="1"
                        max="1440"
                        disabled={readOnly}
                        value={policy.target_response_minutes}
                        onChange={(event) => patchPolicy(index, { target_response_minutes: Number(event.target.value) })}
                        className="h-8 font-mono text-[11px]"
                      />
                    </div>
                    <div className="w-36">
                      <Label htmlFor={`sla-resolution-${index}`}>{policy.priority} Resolution (minutes)</Label>
                      <Input
                        id={`sla-resolution-${index}`}
                        type="number"
                        min="1"
                        max="10080"
                        disabled={readOnly}
                        value={policy.target_resolution_minutes}
                        onChange={(event) => patchPolicy(index, { target_resolution_minutes: Number(event.target.value) })}
                        className="h-8 font-mono text-[11px]"
                      />
                    </div>
                    <div className="w-28">
                      <Label htmlFor={`sla-warning-${index}`}>Warn at %</Label>
                      <Input
                        id={`sla-warning-${index}`}
                        type="number"
                        min="1"
                        max="100"
                        disabled={readOnly}
                        value={policy.warning_threshold_pct}
                        onChange={(event) => patchPolicy(index, { warning_threshold_pct: Number(event.target.value) })}
                        className="h-8 font-mono text-[11px]"
                      />
                    </div>
                    <div className="flex items-center gap-3 pb-1">
                      <span className="flex items-center gap-1 text-[10px] text-fg-muted">
                        Slack
                        <Toggle
                          checked={policy.notify_slack}
                          onChange={(value) => patchPolicy(index, { notify_slack: value })}
                          disabled={readOnly}
                          label="Notify Slack"
                        />
                      </span>
                      <span className="flex items-center gap-1 text-[10px] text-fg-muted">
                        GitLab @
                        <Toggle
                          checked={policy.notify_gitlab_mention}
                          onChange={(value) => patchPolicy(index, { notify_gitlab_mention: value })}
                          disabled={readOnly}
                          label="Notify GitLab mention"
                        />
                      </span>
                    </div>
                  </div>
                  <Field
                    label="Escalation mentions"
                    htmlFor={`sla-mentions-${index}`}
                    hint="Comma separated GitLab handles pinged on pre-breach alerts."
                    className="mt-2"
                  >
                    <Input
                      id={`sla-mentions-${index}`}
                      disabled={readOnly}
                      value={policy.escalation_mentions.join(', ')}
                      onChange={(event) =>
                        patchPolicy(index, {
                          escalation_mentions: event.target.value
                            .split(',')
                            .map((value) => value.trim())
                            .filter(Boolean),
                        })
                      }
                      placeholder="@oncall-sre, @platform-lead"
                      className="h-8 font-mono text-[11px]"
                    />
                  </Field>
                </div>
              ))}
            </div>
          </section>

          {/* Routing matrix */}
          <section className="surface">
            <div className="surface-header">
              <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
                <GitFork className="h-3.5 w-3.5 text-accent" /> Escalation routing matrix
              </h3>
              <Button
                variant="ghost"
                size="xs"
                disabled={readOnly}
                onClick={() => patch({ routing_rules: [...form.routing_rules, DEFAULT_RULE()] })}
              >
                <Plus className="h-3 w-3" /> Add rule
              </Button>
            </div>
            <div className="space-y-2 p-3.5">
              <p className="text-[10.5px] text-fg-muted">
                Routing maps a triage category/component to the downstream repository used by Clone / Escalate.
              </p>
              {form.routing_rules.length === 0 && (
                <EmptyState title="No routing rules" description="Escalations fall back to the source project." />
              )}
              {form.routing_rules.map((rule, index) => (
                <div key={rule.id ?? `rule-${index}`} className="rounded-lg border border-border bg-elevated/40 p-3">
                  <div className="mb-2 flex items-center gap-2">
                    <span className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[9.5px] text-fg-muted">
                      priority {rule.priority_order}
                    </span>
                    <span className="text-[10.5px] font-medium text-fg">{rule.name}</span>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="ml-auto"
                      disabled={readOnly}
                      aria-label={`Remove routing rule ${rule.name}`}
                      onClick={() => patch({ routing_rules: form.routing_rules.filter((_, i) => i !== index) })}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                    <Field label="Rule name" htmlFor={`rule-name-${index}`}>
                      <Input
                        id={`rule-name-${index}`}
                        value={rule.name}
                        disabled={readOnly}
                        onChange={(event) => patchRule(index, { name: event.target.value })}
                        className="h-8 text-[11px]"
                      />
                    </Field>
                    <Field label="Category" htmlFor={`rule-category-${index}`}>
                      <Select
                        id={`rule-category-${index}`}
                        value={rule.category ?? ''}
                        disabled={readOnly}
                        onChange={(event) =>
                          patchRule(index, { category: (event.target.value || null) as IssueCategory | null })
                        }
                        className="h-8 text-[11px]"
                      >
                        <option value="">Any category</option>
                        {CATEGORIES.map((category) => (
                          <option key={category} value={category}>
                            {category}
                          </option>
                        ))}
                      </Select>
                    </Field>
                    <Field label="Target project ID" htmlFor={`rule-project-${index}`}>
                      <Input
                        id={`rule-project-${index}`}
                        type="number"
                        min="1"
                        max="999999999"
                        value={rule.target_project_id || ''}
                        disabled={readOnly}
                        onChange={(event) => patchRule(index, { target_project_id: Number(event.target.value) })}
                        className="h-8 font-mono text-[11px]"
                        placeholder="e.g. 86868711"
                      />
                    </Field>
                    <Field label="Target project name" htmlFor={`rule-project-name-${index}`}>
                      <Input
                        id={`rule-project-name-${index}`}
                        value={rule.target_project_name ?? ''}
                        disabled={readOnly}
                        onChange={(event) => patchRule(index, { target_project_name: event.target.value })}
                        placeholder="group/project"
                        className="h-8 text-[11px]"
                      />
                    </Field>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-3">
                    <Field label="Auto labels" htmlFor={`rule-labels-${index}`} className="min-w-[220px] flex-1">
                      <Input
                        id={`rule-labels-${index}`}
                        value={rule.auto_labels.join(', ')}
                        disabled={readOnly}
                        onChange={(event) =>
                          patchRule(index, {
                            auto_labels: event.target.value
                              .split(',')
                              .map((value) => value.trim())
                              .filter(Boolean),
                          })
                        }
                        className="h-8 font-mono text-[11px]"
                        placeholder="team::platform, escalated"
                      />
                    </Field>
                    <Field label="Priority order" htmlFor={`rule-order-${index}`} className="w-28">
                      <Input
                        id={`rule-order-${index}`}
                        type="number"
                        min={1}
                        value={rule.priority_order}
                        disabled={readOnly}
                        onChange={(event) => patchRule(index, { priority_order: Number(event.target.value) })}
                        className="h-8 font-mono text-[11px]"
                      />
                    </Field>
                    <span className="flex items-center gap-1.5 pb-1 text-[10px] text-fg-muted">
                      Active
                      <Toggle
                        checked={rule.is_active}
                        onChange={(value) => patchRule(index, { is_active: value })}
                        disabled={readOnly}
                        label="Rule active"
                      />
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* Golden examples */}
          <section className="surface">
            <div className="surface-header">
              <h3 className="flex items-center gap-2 text-[12px] font-semibold text-fg">
                <ListChecks className="h-3.5 w-3.5 text-accent" /> Golden Examples
              </h3>
              <Badge variant={isAdmin ? 'success' : 'neutral'} size="xs">
                {isAdmin ? 'admin can delete' : 'read only'}
              </Badge>
            </div>
            <div className="space-y-3 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="max-w-xl text-[10.5px] text-fg-muted">
                  Human edits captured by the feedback loop.{' '}
                  {isAdmin ? 'You can prune examples;' : 'Admins can prune examples;'} every decision feeds the
                  few-shot prompt context.
                </p>
                <div className="relative w-56">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3 w-3 -translate-y-1/2 text-fg-subtle" />
                  <Input
                    value={goldenFilter}
                    onChange={(event) => setGoldenFilter(event.target.value)}
                    placeholder="Filter golden examples…"
                    className="h-7 pl-7 text-[11px]"
                    aria-label="Filter golden examples"
                  />
                </div>
              </div>

              <div className="space-y-2">
                {goldenQuery.isLoading && [0, 1, 2].map((index) => <Skeleton key={index} className="h-20 w-full" />)}

                {goldenQuery.isError && (
                  <EmptyState
                    icon={<AlertTriangle className="h-6 w-6" />}
                    title="Golden examples unavailable"
                    description="GET /api/v1/feedback/golden-examples failed."
                    action={
                      <Button variant="secondary" size="sm" onClick={() => void goldenQuery.refetch()}>
                        Retry
                      </Button>
                    }
                  />
                )}

                {!goldenQuery.isLoading && !goldenQuery.isError && goldenRows.length === 0 && (
                  <EmptyState
                    icon={<Sparkles className="h-6 w-6" />}
                    title="No golden examples yet"
                    description="Approve a triage with an edited reply or overridden category/priority to capture the first example."
                  />
                )}

                {goldenRows.map((example) => (
                  <div key={example.id} className="overflow-hidden rounded-lg border border-border bg-panel">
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
                          <span className="font-mono text-[9.5px] text-fg-subtle">
                            · {formatDateTime(example.created_at)}
                          </span>
                        </div>
                      </div>
                      <Button
                        variant="ghost"
                        size="xs"
                        disabled={!isAdmin || deleteGoldenMutation.isPending}
                        title={isAdmin ? 'Delete golden example' : 'Admin role required'}
                        onClick={() => deleteGoldenMutation.mutate(example.id)}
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
                        <p className="mb-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-teal">
                          Human edit {example.diff_summary ? `· ${example.diff_summary}` : ''}
                        </p>
                        <p className="line-clamp-3 whitespace-pre-wrap border-l-2 border-teal/50 pl-2 font-mono text-[10px] leading-relaxed text-fg">
                          {example.edited_reply}
                        </p>
                      </div>
                    </div>

                    {example.final_labels.length > 0 && (
                      <div className="flex flex-wrap gap-1 border-t border-border px-3 py-2">
                        {example.final_labels.map((label) => (
                          <Badge key={label} variant="outline" size="xs" className="font-mono">
                            {label}
                          </Badge>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </section>
        </div>
      </div>

      {/* Save bar */}
      <div className="shrink-0 border-t border-border bg-panel/95 px-5 py-2.5 backdrop-blur">
        <div className="mx-auto flex max-w-4xl items-center justify-between gap-3">
          <p className="flex items-center gap-2 text-[10.5px] text-fg-subtle">
            <span className="font-mono">PUT /api/v1/rules</span>
            {dirty ? <Badge variant="warning" size="xs">unsaved</Badge> : <Badge variant="success" size="xs">synced</Badge>}
          </p>
          <div className="flex items-center gap-1.5">
            <Button
              variant="ghost"
              size="sm"
              disabled={!dirty || readOnly}
              onClick={() => setForm(JSON.parse(baseline) as PlatformRulesConfig)}
            >
              <RotateCcw className="h-3 w-3" /> Reset
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={readOnly || !dirty}
              loading={saveMutation.isPending}
              onClick={() => form && saveMutation.mutate(form)}
              title={readOnly ? 'Admin role required' : 'Persist rules'}
            >
              <Save className="h-3.5 w-3.5" /> Save Rules &amp; Guardrails
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
};
