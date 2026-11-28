import React from 'react';
import { cn } from '../../lib/utils';

export interface TabItem {
  id: string;
  label: React.ReactNode;
  count?: number;
}

export interface TabsProps {
  items: TabItem[];
  value: string;
  onChange: (id: string) => void;
  className?: string;
  ariaLabel?: string;
}

export const Tabs: React.FC<TabsProps> = ({ items, value, onChange, className, ariaLabel }) => {
  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    event.preventDefault();
    const index = items.findIndex((item) => item.id === value);
    const next =
      event.key === 'ArrowRight'
        ? (index + 1) % items.length
        : (index - 1 + items.length) % items.length;
    onChange(items[next].id);
  };

  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      onKeyDown={onKeyDown}
      className={cn('flex items-center gap-1 border-b border-border px-1', className)}
    >
      {items.map((item) => {
        const active = item.id === value;
        return (
          <button
            key={item.id}
            role="tab"
            type="button"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            onClick={() => onChange(item.id)}
            className={cn(
              'relative -mb-px flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs transition-colors',
              active
                ? 'border-accent font-bold text-accent'
                : 'border-transparent font-medium text-fg-muted hover:border-border hover:text-fg'
            )}
          >
            {item.label}
            {typeof item.count === 'number' && (
              <span className="rounded-full bg-muted px-1.5 py-0.5 font-mono text-[9.5px] text-fg-muted">
                {item.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
};
