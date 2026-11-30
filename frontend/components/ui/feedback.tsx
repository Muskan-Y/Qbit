import type { ReactNode } from "react";
import { AlertTriangle, Info, Loader2, XCircle } from "lucide-react";
import { cn } from "@/lib/utils";

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("animate-pulse rounded-lg bg-surface-2", className)} />;
}

export function Spinner({ className, label = "Loading" }: { className?: string; label?: string }) {
  return (
    <span role="status" className="inline-flex items-center">
      <Loader2 aria-hidden className={cn("h-4 w-4 animate-spin", className)} />
      <span className="sr-only">{label}</span>
    </span>
  );
}

type AlertTone = "info" | "warn" | "bad";
const alertStyles: Record<AlertTone, { cls: string; Icon: typeof Info; title: string }> = {
  info: { cls: "bg-primary-soft text-fg", Icon: Info, title: "Note" },
  warn: { cls: "bg-warn-soft text-fg", Icon: AlertTriangle, title: "Warning" },
  bad: { cls: "bg-bad-soft text-fg", Icon: XCircle, title: "Error" },
};

export function Alert({
  tone = "info",
  title,
  children,
  className,
  action,
}: {
  tone?: AlertTone;
  title?: string;
  children?: ReactNode;
  className?: string;
  action?: ReactNode;
}) {
  const { cls, Icon, title: fallback } = alertStyles[tone];
  const iconColor = tone === "bad" ? "text-bad" : tone === "warn" ? "text-warn" : "text-primary";
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={cn("flex gap-3 rounded-lg p-3 text-sm", cls, className)}>
      <Icon aria-hidden className={cn("mt-0.5 h-4 w-4 shrink-0", iconColor)} />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{title ?? fallback}</p>
        {children && <div className="mt-0.5 text-fg-2 [overflow-wrap:anywhere]">{children}</div>}
      </div>
      {action}
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border px-6 py-12 text-center">
      {icon && <div className="text-muted">{icon}</div>}
      <p className="font-medium text-fg">{title}</p>
      {children && <div className="max-w-md text-sm text-fg-2">{children}</div>}
    </div>
  );
}
