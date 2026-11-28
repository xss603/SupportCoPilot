import React from 'react';
import { cn, type Tone } from '../../lib/utils';

export type BadgeVariant = Tone | 'outline';

const tones: Record<BadgeVariant, string> = {
  neutral: 'bg-muted text-fg-muted border-transparent',
  accent: 'bg-accent-soft text-accent border-transparent',
  success: 'bg-teal-soft text-teal border-transparent',
  warning: 'bg-warning-soft text-warning border-transparent',
  danger: 'bg-danger-soft text-danger border-transparent',
  info: 'bg-accent-soft text-accent border-transparent',
  outline: 'bg-transparent text-fg-muted border-border',
};

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
  size?: 'xs' | 'sm';
  dot?: boolean;
}

export const Badge: React.FC<BadgeProps> = ({
  className,
  variant = 'neutral',
  size = 'xs',
  dot,
  children,
  ...props
}) => (
  <span
    className={cn(
      'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border font-semibold',
      size === 'xs' ? 'px-2 py-0.5 text-[10px]' : 'px-2.5 py-1 text-xs',
      tones[variant],
      className
    )}
    {...props}
  >
    {dot && <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />}
    {children}
  </span>
);

export const StatusDot: React.FC<{ tone?: Tone; pulse?: boolean; label?: string }> = ({
  tone = 'success',
  pulse,
  label,
}) => {
  const colour: Record<Tone, string> = {
    neutral: 'bg-fg-subtle',
    accent: 'bg-accent',
    success: 'bg-success',
    warning: 'bg-warning',
    danger: 'bg-danger',
    info: 'bg-info',
  };
  return (
    <span
      role={label ? 'img' : undefined}
      aria-label={label}
      className={cn('inline-block h-1.5 w-1.5 shrink-0 rounded-full', colour[tone], pulse && 'animate-pulse')}
    />
  );
};
