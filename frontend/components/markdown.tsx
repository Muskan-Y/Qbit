"use client";

import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { cn } from "@/lib/utils";

export function Markdown({
  children,
  className,
  onCitation,
}: {
  children: string;
  className?: string;
  onCitation?: (n: number) => void;
}) {
  const components: Components = {
    a({ href, children: kids, ...rest }) {
      const m = href?.match(/^#cite-(\d+)$/);
      if (m) {
        const n = Number(m[1]);
        return (
          <button
            type="button"
            onClick={() => onCitation?.(n)}
            className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-primary-soft px-1 align-text-top text-[11px] font-semibold text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            aria-label={`Show source ${n}`}
          >
            {n}
          </button>
        );
      }
      return (
        <a href={href} target="_blank" rel="noreferrer noopener" {...rest}>
          {kids}
        </a>
      );
    },
    table({ children: kids }) {
      return (
        <div className="my-3 overflow-x-auto">
          <table>{kids}</table>
        </div>
      );
    },
  };
  // Turn "[3]" citation markers (not markdown links) into in-page links rendered as chips.
  const text = onCitation ? children.replace(/\[(\d{1,2})\](?!\()/g, "[$1](#cite-$1)") : children;
  return (
    <div className={cn("markdown", className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  );
}
