"use client";

import Link from "next/link";
import { RotateCw, Trash2 } from "lucide-react";
import { StatusBadge, docLabel } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Td } from "@/components/ui/table";
import { Spinner } from "@/components/ui/feedback";
import { fmtDate } from "@/lib/format";
import type { DocumentSummary } from "@/lib/types";

export function DocSummaryRow({
  doc,
  busy,
  onDelete,
  onReprocess,
}: {
  doc: DocumentSummary;
  busy: boolean;
  onDelete: () => void;
  onReprocess: () => void;
}) {
  const done = doc.status === "completed" || doc.status === "failed";
  return (
    <tr className="align-top">
      <Td className="max-w-[16rem]">
        {doc.status === "completed" ? (
          <Link href={`/documents/${doc.id}`} className="font-medium text-primary hover:underline [overflow-wrap:anywhere]">
            {docLabel(doc)}
          </Link>
        ) : (
          <span className="font-medium [overflow-wrap:anywhere]">{docLabel(doc)}</span>
        )}
        <p className="mt-0.5 text-xs text-muted [overflow-wrap:anywhere]">
          {doc.file_name} · {doc.file_type.toUpperCase()}
          {doc.page_count ? ` · ${doc.page_count} pages` : ""}
          {doc.ocr_pages ? ` · ${doc.ocr_pages} OCR` : ""}
        </p>
        {doc.status === "failed" && doc.status_detail && (
          <p className="mt-1 text-xs text-bad [overflow-wrap:anywhere]">{doc.status_detail}</p>
        )}
      </Td>
      <Td>
        <StatusBadge status={doc.status} />
      </Td>
      <Td className="tnum hidden md:table-cell">
        {doc.years.length ? `FY${Math.min(...doc.years)}–FY${Math.max(...doc.years)}` : "—"}
      </Td>
      <Td className="tnum hidden md:table-cell">{doc.validation_score != null ? `${doc.validation_score}/100` : "—"}</Td>
      <Td className="hidden whitespace-nowrap text-fg-2 lg:table-cell">{fmtDate(doc.upload_time)}</Td>
      <Td className="text-right">
        <div className="flex justify-end gap-1">
          {busy && <Spinner className="m-2" />}
          <Button
            variant="ghost"
            size="icon"
            disabled={!done || busy}
            onClick={onReprocess}
            aria-label={`Reprocess ${doc.file_name}`}
            title="Reprocess"
          >
            <RotateCw aria-hidden className="h-4 w-4" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            disabled={busy}
            onClick={onDelete}
            aria-label={`Delete ${doc.file_name}`}
            title="Delete"
            className="hover:text-bad"
          >
            <Trash2 aria-hidden className="h-4 w-4" />
          </Button>
        </div>
      </Td>
    </tr>
  );
}
