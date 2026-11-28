import React from 'react';
import { cn } from '../../lib/utils';

export const Skeleton: React.FC<{ className?: string }> = ({ className }) => (
  <div className={cn('relative overflow-hidden rounded-md bg-muted', className)}>
    <div className="absolute inset-0 -translate-x-full animate-shimmer bg-gradient-to-r from-transparent via-white/5 to-transparent" />
  </div>
);

export const Kbd: React.FC<{ children: React.ReactNode; className?: string }> = ({ children, className }) => (
  <kbd className={cn('kbd', className)}>{children}</kbd>
);

export interface EmptyStateProps {
  icon?: React.ReactNode;
  title: React.ReactNode;
  description?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}

export const EmptyState: React.FC<EmptyStateProps> = ({ icon, title, description, action, className }) => (
  <div className={cn('flex flex-col items-center justify-center gap-2 px-6 py-12 text-center', className)}>
    {icon && <div className="text-fg-subtle">{icon}</div>}
    <p className="text-xs font-medium text-fg">{title}</p>
    {description && <p className="max-w-sm text-[11.5px] text-fg-muted">{description}</p>}
    {action && <div className="mt-2">{action}</div>}
  </div>
);

export const Spinner: React.FC<{ className?: string }> = ({ className }) => (
  <span
    aria-label="Loading"
    role="status"
    className={cn('inline-block h-3.5 w-3.5 animate-spin rounded-full border-[1.5px] border-current border-t-transparent', className)}
  />
);

export const ErrorState: React.FC<{ title?: string; message?: string; onRetry?: () => void }> = ({
  title = 'Could not load this data',
  message,
  onRetry,
}) => (
  <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
    <p className="text-xs font-medium text-danger">{title}</p>
    {message && <p className="max-w-md text-[11.5px] text-fg-muted">{message}</p>}
    {onRetry && (
      <button
        type="button"
        onClick={onRetry}
        className="mt-1 rounded-md border border-border px-2.5 py-1 text-[11px] text-fg-muted hover:bg-muted hover:text-fg"
      >
        Retry
      </button>
    )}
  </div>
);

export const Divider: React.FC<{ className?: string }> = ({ className }) => (
  <div className={cn('h-px w-full bg-border', className)} />
);

export const ProgressBar: React.FC<{ value: number; tone?: string; className?: string; label?: string }> = ({
  value,
  tone = 'bg-accent',
  className,
  label,
}) => (
  <div
    className={cn('h-1.5 w-full overflow-hidden rounded-full bg-muted', className)}
    role="progressbar"
    aria-valuenow={Math.round(value * 100)}
    aria-valuemin={0}
    aria-valuemax={100}
    aria-label={label}
  >
    <div className={cn('h-full rounded-full transition-all', tone)} style={{ width: `${Math.max(0, Math.min(100, value * 100))}%` }} />
  </div>
);
