import React from 'react';
import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-react';
import { cn } from '../lib/utils';

export type ToastKind = 'success' | 'error' | 'info' | 'warning';

export interface ToastItem {
  id: number;
  kind: ToastKind;
  message: string;
  description?: string;
}

type Push = (kind: ToastKind, message: string, description?: string) => void;

const ToastContext = React.createContext<Push>(() => {});

export const useToast = (): Push => React.useContext(ToastContext);

const styles: Record<ToastKind, { border: string; icon: React.ElementType; iconClass: string }> = {
  success: { border: 'border-success/40', icon: CheckCircle2, iconClass: 'text-success' },
  error: { border: 'border-danger/40', icon: AlertTriangle, iconClass: 'text-danger' },
  warning: { border: 'border-warning/40', icon: AlertTriangle, iconClass: 'text-warning' },
  info: { border: 'border-info/40', icon: Info, iconClass: 'text-info' },
};

export const ToastProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [toasts, setToasts] = React.useState<ToastItem[]>([]);
  const timers = React.useRef(new Map<number, number>());

  const dismiss = React.useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
    const timer = timers.current.get(id);
    if (timer) {
      window.clearTimeout(timer);
      timers.current.delete(id);
    }
  }, []);

  const push = React.useCallback<Push>(
    (kind, message, description) => {
      const id = Date.now() + Math.random();
      setToasts((current) => [...current.slice(-3), { id, kind, message, description }]);
      timers.current.set(
        id,
        window.setTimeout(() => dismiss(id), kind === 'error' ? 7000 : 4500)
      );
    },
    [dismiss]
  );

  React.useEffect(
    () => () => {
      timers.current.forEach((timer) => window.clearTimeout(timer));
      timers.current.clear();
    },
    []
  );

  return (
    <ToastContext.Provider value={push}>
      {children}
      <div
        className="pointer-events-none fixed bottom-4 right-4 z-[120] flex w-[min(94vw,380px)] flex-col gap-2"
        aria-live="polite"
        aria-atomic="false"
      >
        {toasts.map((toast) => {
          const style = styles[toast.kind];
          const Icon = style.icon;
          return (
            <div
              key={toast.id}
              role="status"
              className={cn(
                'pointer-events-auto flex items-start gap-2.5 rounded-lg border bg-panel/95 px-3 py-2.5 shadow-pop backdrop-blur animate-fade-in',
                style.border
              )}
            >
              <Icon className={cn('mt-0.5 h-4 w-4 shrink-0', style.iconClass)} />
              <div className="min-w-0 flex-1">
                <p className="text-[11.5px] font-medium text-fg">{toast.message}</p>
                {toast.description && (
                  <p className="mt-0.5 text-[10.5px] leading-snug text-fg-muted">{toast.description}</p>
                )}
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => dismiss(toast.id)}
                className="rounded p-0.5 text-fg-subtle hover:bg-muted hover:text-fg"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
};
