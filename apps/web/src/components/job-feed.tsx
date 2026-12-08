"use client";

import { useReducer, useRef } from "react";

import { HiddenJobs } from "@/components/hidden-jobs";
import { JobCard } from "@/components/job-card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { feedReducer, initialFeed } from "@/lib/feed";
import { SseParser } from "@/lib/sse";
import type { MatchEvent } from "@/lib/types";

const EVENTS = new Set(["job", "filtered", "verdict", "verdict_failed", "done", "error"]);

/**
 * The job feed. A Client Component ("use client"): it runs in the browser,
 * holds state and reads the stream. It only talks to this Next.js app
 * (/api/matches), which adds the API token on the server.
 */
export function JobFeed() {
  const [state, dispatch] = useReducer(feedReducer, initialFeed);
  const running = useRef<AbortController | null>(null);
  const busy = state.status === "loading" || state.status === "streaming";

  async function findMatches() {
    running.current?.abort();
    const abort = new AbortController();
    running.current = abort;
    dispatch({ type: "start" });
    try {
      const response = await fetch("/api/matches?top=10", { signal: abort.signal });
      if (!response.ok || !response.body) {
        const body = (await response.json().catch(() => null)) as { detail?: string } | null;
        dispatch({ type: "fail", message: body?.detail ?? `request failed (${response.status})` });
        return;
      }
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      const parser = new SseParser();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        for (const message of parser.push(value)) {
          if (!EVENTS.has(message.event)) continue; // unknown event: ignore, don't crash
          const event = { event: message.event, data: JSON.parse(message.data) } as MatchEvent;
          dispatch({ type: "event", event });
        }
      }
    } catch {
      if (!abort.signal.aborted) dispatch({ type: "fail", message: "lost the connection" });
    }
  }

  function stop() {
    running.current?.abort(); // the server cancels its pending verdict calls too
    dispatch({ type: "fail", message: "stopped" });
  }

  const withVerdict = state.jobs.filter((job) => job.verdict).length;
  const failed = Object.keys(state.failed).length;

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={findMatches} disabled={busy}>
          {busy ? "Matching…" : "Find matches"}
        </Button>
        {busy && (
          <Button variant="outline" onClick={stop}>
            Stop
          </Button>
        )}
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {state.status === "loading" && "Searching jobs for your CV…"}
          {state.status !== "loading" &&
            state.jobs.length > 0 &&
            `${state.jobs.length} jobs · ${withVerdict} checked${failed ? ` · ${failed} failed` : ""}`}
          {state.status === "done" && state.cost !== null && ` · cost $${state.cost}`}
        </p>
      </div>

      {state.status === "error" && state.error !== "stopped" && (
        <Alert variant="destructive">
          <AlertTitle>Couldn&apos;t get matches</AlertTitle>
          <AlertDescription>{state.error}</AlertDescription>
        </Alert>
      )}

      {state.status === "loading" && (
        <div className="flex flex-col gap-4">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-36 w-full" />
          ))}
        </div>
      )}

      <ol className="flex flex-col gap-4">
        {state.jobs.map((job) => (
          <li key={job.job_id}>
            <JobCard job={job} failed={state.failed[job.job_id]} />
          </li>
        ))}
      </ol>

      {state.hidden.length > 0 && <HiddenJobs jobs={state.hidden} />}
    </section>
  );
}
