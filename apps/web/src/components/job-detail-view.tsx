"use client";

import { useEffect, useReducer, useRef, useState } from "react";

import { AdText, Legend } from "@/components/ad-text";
import { ApplyPanel } from "@/components/apply-panel";
import { VerdictPanel } from "@/components/verdict-panel";
import { initialVerdict, verdictReducer } from "@/lib/job-verdict";
import { readSse } from "@/lib/sse";
import type { JobDetail, JobVerdictEvent } from "@/lib/types";

const EVENTS = new Set(["status", "verdict", "done", "error"]);

/**
 * The ad and its fit verdict. The ad arrives with the page (rendered on the
 * server); the verdict streams in afterwards from /api/jobs/{id}/verdict.
 * Opening a job asks for its verdict right away: one small-model call, or
 * free when it's cached.
 */
export function JobDetailView({ job }: { job: JobDetail }) {
  const [state, dispatch] = useReducer(verdictReducer, initialVerdict);
  const [attempt, setAttempt] = useState(0); // bumped by "Try again"
  const [active, setActive] = useState<string | null>(null);
  const loaded = useRef(false);

  useEffect(() => {
    // Next.js keeps a page mounted but hidden when you navigate away, and runs
    // this effect again when you come back: no new request if we have a verdict
    if (loaded.current) return;
    const abort = new AbortController();

    async function load() {
      try {
        const response = await fetch(`/api/jobs/${job.job_id}/verdict`, { signal: abort.signal });
        if (!response.ok || !response.body) {
          const body = (await response.json().catch(() => null)) as { detail?: string } | null;
          dispatch({ type: "fail", message: body?.detail ?? `request failed (${response.status})` });
          return;
        }
        for await (const message of readSse(response.body)) {
          if (!EVENTS.has(message.event)) continue;
          const event = { event: message.event, data: JSON.parse(message.data) } as JobVerdictEvent;
          if (event.event === "verdict") loaded.current = true;
          dispatch({ type: "event", event });
        }
      } catch {
        if (!abort.signal.aborted) dispatch({ type: "fail", message: "lost the connection" });
      }
    }

    void load();
    return () => abort.abort(); // page left or hidden: the server stops the LLM call
  }, [job.job_id, attempt]);

  function retry() {
    loaded.current = false;
    dispatch({ type: "start" });
    setAttempt((n) => n + 1);
  }

  function show(key: string) {
    setActive(key);
    document.getElementById(`hl-${key}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <aside className="lg:sticky lg:top-6 lg:order-2 lg:max-h-[calc(100vh-3rem)] lg:self-start lg:overflow-y-auto">
        <VerdictPanel state={state} onRetry={retry} onPoint={setActive} onShow={show} />
      </aside>
      <article className="flex flex-col gap-4 lg:order-1">
        {/* In the wide column: the drafts need room to be read */}
        <ApplyPanel jobId={job.job_id} />
        {state.highlights.length > 0 && <Legend />}
        <AdText job={job} highlights={state.highlights} active={active} />
      </article>
    </div>
  );
}
