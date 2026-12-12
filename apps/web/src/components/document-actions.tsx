"use client"; // clipboard and file download are browser APIs

import { Check, Copy, Download } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";

/** Copy a document's text, or save it as a Markdown file. */
export function DocumentActions({ text, filename }: { text: string; filename: string }) {
  const [copied, setCopied] = useState<"yes" | "failed" | null>(null);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("yes");
    } catch {
      setCopied("failed"); // e.g. the page isn't focused, or the permission was denied
    }
    setTimeout(() => setCopied(null), 2000);
  }

  function download() {
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
    const link = Object.assign(document.createElement("a"), { href: url, download: filename });
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="flex items-center gap-2">
      <span aria-live="polite" className="text-xs text-muted-foreground">
        {copied === "yes" && "Copied"}
        {copied === "failed" && "Couldn't copy"}
      </span>
      <Button size="sm" variant="outline" onClick={copy}>
        {copied === "yes" ? <Check /> : <Copy />}
        Copy
      </Button>
      <Button size="sm" variant="outline" onClick={download}>
        <Download />
        .md
      </Button>
    </div>
  );
}
