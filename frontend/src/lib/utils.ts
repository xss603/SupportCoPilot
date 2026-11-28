import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

export function pct(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return `${(value * 100).toFixed(digits)}%`;
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return new Intl.NumberFormat('en-US').format(value);
}

export function formatDateTime(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString(undefined, {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function formatDate(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleDateString(undefined, { month: 'short', day: '2-digit' });
}

export function formatRelative(value?: string | null): string {
  if (!value) return '—';
  const then = new Date(value).getTime();
  if (Number.isNaN(then)) return '—';
  const delta = Date.now() - then;
  const abs = Math.abs(delta);
  const minute = 60_000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (abs < minute) return 'just now';
  if (abs < hour) return `${Math.round(abs / minute)}m ${delta >= 0 ? 'ago' : 'from now'}`;
  if (abs < day) return `${Math.round(abs / hour)}h ${delta >= 0 ? 'ago' : 'from now'}`;
  if (abs < 7 * day) return `${Math.round(abs / day)}d ${delta >= 0 ? 'ago' : 'from now'}`;
  return formatDate(value);
}

/** Compacts a duration in seconds into `2h 14m` / `48s` / `3d 4h`. */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—';
  const negative = seconds < 0;
  const total = Math.abs(Math.round(seconds));
  const day = 86_400;
  const hour = 3_600;
  const minute = 60;
  let out: string;
  if (total >= day) out = `${Math.floor(total / day)}d ${Math.floor((total % day) / hour)}h`;
  else if (total >= hour) out = `${Math.floor(total / hour)}h ${Math.floor((total % hour) / minute)}m`;
  else if (total >= minute) out = `${Math.floor(total / minute)}m ${total % minute}s`;
  else out = `${total}s`;
  return negative ? `-${out}` : out;
}

export function formatCountdown(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—';
  if (seconds < 0) return `${formatDuration(seconds)} overdue`;
  return `${formatDuration(seconds)} left`;
}

export function initials(name?: string | null): string {
  if (!name) return '?';
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  if (parts.length === 0) return '?';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

export function truncate(value: string, max: number): string {
  return value.length <= max ? value : `${value.slice(0, Math.max(0, max - 1))}…`;
}

/** Only http(s), mailto and same-origin relative links may become anchors. */
export function safeHref(href?: string | null): string | undefined {
  if (!href) return undefined;
  const value = href.trim();
  if (value.startsWith('/') || value.startsWith('#')) return value;
  try {
    const url = new URL(value);
    if (['http:', 'https:', 'mailto:'].includes(url.protocol)) return url.toString();
  } catch {
    return undefined;
  }
  return undefined;
}

export async function copyText(value: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    return false;
  }
}

export function downloadText(filename: string, content: string, mime = 'text/markdown'): void {
  const blob = new Blob([content], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export type Tone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger' | 'info';

export function priorityTone(priority?: string | null): Tone {
  switch (priority) {
    case 'P1':
      return 'danger';
    case 'P2':
      return 'warning';
    case 'P3':
      return 'info';
    default:
      return 'neutral';
  }
}

export function statusTone(status?: string | null): Tone {
  switch (status) {
    case 'auto_resolved':
      return 'success';
    case 'pending_approval':
      return 'warning';
    case 'human_review':
      return 'danger';
    case 'triaging':
    case 'ingested':
      return 'info';
    default:
      return 'neutral';
  }
}

export function slaTone(status?: string | null): Tone {
  switch (status) {
    case 'breached':
      return 'danger';
    case 'at_risk':
      return 'warning';
    case 'ok':
      return 'success';
    default:
      return 'neutral';
  }
}

export function actionTone(status?: string | null): Tone {
  switch ((status || '').toUpperCase()) {
    case 'EXECUTED':
      return 'success';
    case 'APPROVED':
      return 'info';
    case 'FAILED':
      return 'danger';
    case 'REJECTED':
      return 'neutral';
    default:
      return 'accent';
  }
}

export function confidenceTone(confidence?: number | null): Tone {
  if (confidence === null || confidence === undefined) return 'neutral';
  if (confidence >= 0.85) return 'success';
  if (confidence >= 0.65) return 'warning';
  return 'danger';
}
