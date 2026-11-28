import React from 'react';
import { cn } from '../../lib/utils';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'success' | 'outline';
export type ButtonSize = 'xs' | 'sm' | 'md' | 'icon';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
}

const variants: Record<ButtonVariant, string> = {
  primary:
    'bg-accent text-white shadow-[0_4px_12px_rgba(45,96,255,0.25)] hover:bg-accent/90 active:scale-[0.98] border border-transparent font-semibold',
  secondary:
    'bg-panel text-fg border border-border hover:bg-muted hover:border-border-strong font-medium',
  ghost: 'text-fg-muted hover:bg-muted hover:text-fg border border-transparent',
  danger: 'bg-danger text-white hover:brightness-110 border border-transparent shadow-sm',
  success: 'bg-success text-white font-semibold hover:brightness-110 border border-transparent',
  outline: 'border border-border bg-transparent text-fg hover:bg-muted',
};

const sizes: Record<ButtonSize, string> = {
  xs: 'h-6 px-2.5 text-[11px] gap-1 rounded-lg',
  sm: 'h-8 px-3 text-xs gap-1.5 rounded-xl',
  md: 'h-10 px-4 text-xs gap-2 rounded-xl',
  icon: 'h-8 w-8 justify-center rounded-xl',
};

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = 'secondary', size = 'sm', loading, disabled, children, ...props }, ref) => (
    <button
      ref={ref}
      type={props.type ?? 'button'}
      disabled={disabled || loading}
      className={cn(
        'inline-flex select-none items-center whitespace-nowrap font-medium transition-all',
        'disabled:cursor-not-allowed disabled:opacity-50',
        variants[variant],
        sizes[size],
        className
      )}
      {...props}
    >
      {loading && (
        <span
          aria-hidden="true"
          className="h-3 w-3 animate-spin rounded-full border-[1.5px] border-current border-t-transparent"
        />
      )}
      {children}
    </button>
  )
);
Button.displayName = 'Button';
