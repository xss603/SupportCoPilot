import React from 'react';
import { CornerDownLeft, Search } from 'lucide-react';
import { cn } from '../lib/utils';
import { Dialog, Kbd } from './ui';

export interface PaletteItem {
  id: string;
  label: string;
  group: string;
  hint?: string;
  run: () => void;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  items: PaletteItem[];
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({ open, onClose, items }) => {
  const [query, setQuery] = React.useState('');
  const [index, setIndex] = React.useState(0);

  const filtered = React.useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((item) =>
      `${item.label} ${item.group} ${item.hint ?? ''}`.toLowerCase().includes(needle)
    );
  }, [items, query]);

  React.useEffect(() => {
    if (open) {
      setQuery('');
      setIndex(0);
    }
  }, [open]);

  React.useEffect(() => setIndex(0), [query]);

  const execute = (item?: PaletteItem) => {
    if (!item) return;
    onClose();
    item.run();
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Command palette"
      description="Jump to a view, run an action, or open an issue."
      size="md"
      className="mt-0"
      footer={
        <div className="flex w-full items-center gap-3 text-[10px] text-fg-subtle">
          <span className="mr-auto hidden items-center gap-1 sm:flex">
            <Kbd>⌘K</Kbd>
            to toggle anywhere
          </span>
          <span className="flex items-center gap-1">
            <Kbd>↑</Kbd>
            <Kbd>↓</Kbd>
            Navigate
          </span>
          <span className="flex items-center gap-1">
            <Kbd>↵</Kbd>
            Run
          </span>
          <span className="flex items-center gap-1">
            <Kbd>Esc</Kbd>
            Close
          </span>
        </div>
      }
    >
      <div className="sticky top-0 z-10 -mx-5 -mt-4 mb-2 border-b border-border bg-elevated/95 px-4 py-2.5 backdrop-blur">
        <div className="flex items-center gap-2 rounded-md border border-border bg-elevated px-2.5 shadow-card focus-within:border-accent/60 focus-within:ring-2 focus-within:ring-accent/20">
          <Search className="h-3.5 w-3.5 shrink-0 text-fg-subtle" />
          <input
            data-autofocus
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                event.preventDefault();
                onClose();
                return;
              }
              if (event.key === 'ArrowDown') {
                event.preventDefault();
                setIndex((current) => Math.min(current + 1, Math.max(0, filtered.length - 1)));
              }
              if (event.key === 'ArrowUp') {
                event.preventDefault();
                setIndex((current) => Math.max(0, current - 1));
              }
              if (event.key === 'Enter') {
                event.preventDefault();
                execute(filtered[index]);
              }
            }}
            aria-label="Search commands"
            placeholder="Type a command or search…"
            className="h-9 w-full bg-transparent text-xs text-fg outline-none placeholder:text-fg-subtle"
          />
          <Kbd>Esc</Kbd>
        </div>
      </div>

      <div>
        {filtered.length === 0 && (
          <p className="px-2 py-8 text-center text-[11.5px] text-fg-subtle">
            No matching commands
          </p>
        )}
        {filtered.map((item, position) => {
          const active = position === index;
          return (
            <button
              key={item.id}
              type="button"
              onMouseEnter={() => setIndex(position)}
              onClick={() => execute(item)}
              className={cn(
                'group relative flex w-full items-center justify-between gap-3 rounded-md py-[7px] pl-2.5 pr-2 text-left text-[11.5px] transition-colors',
                active
                  ? 'bg-accent/12 font-medium text-fg ring-1 ring-inset ring-accent/25'
                  : 'text-fg-muted hover:bg-muted/70'
              )}
            >
              {active && (
                <span
                  aria-hidden="true"
                  className="absolute inset-y-1.5 left-0 w-[2px] rounded-full bg-accent"
                />
              )}
              <span className="flex min-w-0 items-center gap-2.5">
                <span className="w-12 shrink-0 text-[9px] font-semibold uppercase tracking-[0.12em] text-fg-subtle">
                  {item.group}
                </span>
                <span className="truncate">{item.label}</span>
              </span>
              {active ? (
                <CornerDownLeft className="h-3 w-3 shrink-0 text-accent" />
              ) : (
                item.hint && <Kbd className="shrink-0">{item.hint}</Kbd>
              )}
            </button>
          );
        })}
      </div>
    </Dialog>
  );
};
