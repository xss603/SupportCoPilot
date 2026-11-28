import React from 'react';
import { Command, CornerDownLeft, Keyboard, MousePointerClick } from 'lucide-react';
import { Dialog, Kbd } from './ui';

interface ShortcutRow {
  keys: React.ReactNode;
  description: string;
}

interface ShortcutSection {
  label: string;
  rows: ShortcutRow[];
}

const SECTIONS: ShortcutSection[] = [
  {
    label: 'Global',
    rows: [
      {
        keys: (
          <span className="flex items-center gap-1">
            <Kbd>⌘</Kbd>
            <Kbd>K</Kbd>
          </span>
        ),
        description: 'Command palette',
      },
      { keys: <Kbd>/</Kbd>, description: 'Focus global search' },
      {
        keys: (
          <span className="flex items-center gap-1">
            <Kbd>1</Kbd>
            <span aria-hidden="true" className="text-fg-subtle">
              –
            </span>
            <Kbd>6</Kbd>
          </span>
        ),
        description: 'Switch view',
      },
      { keys: <Kbd>?</Kbd>, description: 'Show this help' },
      { keys: <Kbd>Esc</Kbd>, description: 'Close dialogs' },
    ],
  },
  {
    label: 'Triage review',
    rows: [
      // Keep the literal "J / K" hint: it is part of the documented shortcut contract.
      { keys: <Kbd>J / K</Kbd>, description: 'Next / previous issue' },
      { keys: <Kbd>A</Kbd>, description: 'Approve selected actions' },
      { keys: <Kbd>C</Kbd>, description: 'Clone / escalate ticket' },
      { keys: <Kbd>E</Kbd>, description: 'Focus the reply composer' },
    ],
  },
];

export const ShortcutsHelp: React.FC<{ open: boolean; onClose: () => void }> = ({ open, onClose }) => (
  <Dialog
    open={open}
    onClose={onClose}
    title="Keyboard shortcuts"
    description="Shortcuts are ignored while typing in an input, textarea or select."
    size="md"
    footer={
      <span className="mr-auto inline-flex items-center gap-1.5 text-[10.5px] text-fg-subtle">
        <MousePointerClick className="h-3 w-3" />
        Tip: <Kbd>A</Kbd> approves only the actions you have ticked in the workbench.
      </span>
    }
  >
    <div className="grid gap-5 sm:grid-cols-2">
      {SECTIONS.map((section) => (
        <section key={section.label}>
          <p className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-fg-subtle">
            {section.label === 'Global' ? (
              <Command className="h-3 w-3" />
            ) : (
              <Keyboard className="h-3 w-3" />
            )}
            {section.label}
          </p>
          <ul className="overflow-hidden rounded-lg border border-border bg-elevated/40">
            {section.rows.map((row) => (
              <li
                key={row.description}
                className="flex min-h-[32px] items-center justify-between gap-2 border-b border-border/60 px-2.5 py-1.5 text-[11.5px] last:border-b-0 hover:bg-muted/50"
              >
                <span className="text-fg-muted">{row.description}</span>
                <span className="flex shrink-0 items-center gap-1 font-mono">{row.keys}</span>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
    <p className="mt-3 flex items-center gap-1.5 text-[10px] text-fg-subtle">
      <CornerDownLeft className="h-3 w-3" />
      Shortcut hints also appear on hover in the sidebar; keys 1–6 switch views.
    </p>
  </Dialog>
);
