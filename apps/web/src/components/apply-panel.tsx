"use client";

import { Check, LoaderCircle, RotateCcw, X } from "lucide-react";
import { useEffect, useReducer, useRef, useState } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import {
  applyReducer,
  initialApply,
  isChangeRequest,
  toolLabel,
  type ApplyState,
} from "@/lib/agent-run";
import { readSse } from "@/lib/sse";
import type { AgentEvent, AgentRun, AgentStep, Drafts } from "@/lib/types";

const EVENTS = new Set(["run", "thinking", "tool_started", "tool", "approval", "done", "error"]);

interface Decision {
  approved: boolean;
  reason: string;
}

/**
 * The apply agent for one job: start it, watch its steps, read its drafts,
 * approve or ask for changes. Nothing is saved until "Approve and save".
 *
 * Each action opens one stream that ends at a pause or the end; the run's
 * state is kept by the API, so the page can be closed and opened again.
 */
export function ApplyPanel({ jobId }: { jobId: string }) {
  const [state, dispatch] = useReducer(applyReducer, initialApply);
  const stream = useRef<AbortController | null>(null);

  useEffect(() => {
    const abort = new AbortController();
    async function load() {
      try {
        const response = await fetch(`/api/jobs/${jobId}/agent-runs/latest`, {
          signal: abort.signal,
        });
        if (response.status === 404) return dispatch({ type: "loaded", run: null });
        if (!response.ok) return dispatch({ type: "fail", message: await errorText(response) });
        dispatch({ type: "loaded", run: (await response.json()) as AgentRun });
      } catch {
        if (!abort.signal.aborted) dispatch({ type: "fail", message: "lost the connection" });
      }
    }
    void load();
    return () => {
      abort.abort();
      stream.current?.abort(); // page left: the API stops the agent's LLM calls
    };
  }, [jobId]);

  async function follow(url: string, body: { decision: Decision | null } | null, fresh: boolean) {
    stream.current?.abort();
    const abort = new AbortController();
    stream.current = abort;
    dispatch({ type: "begin", fresh });
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: body ? { "Content-Type": "application/json" } : undefined,
        body: body ? JSON.stringify(body) : undefined,
        signal: abort.signal,
      });
      if (!response.ok || !response.body) {
        return dispatch({ type: "fail", message: await errorText(response) });
      }
      for await (const message of readSse(response.body)) {
        if (!EVENTS.has(message.event)) continue;
        const event = { event: message.event, data: JSON.parse(message.data) } as AgentEvent;
        dispatch({ type: "event", event });
      }
      dispatch({ type: "ended" });
    } catch {
      if (!abort.signal.aborted) dispatch({ type: "ended" });
    }
  }

  const start = () => follow(`/api/jobs/${jobId}/agent-runs`, null, true);
  const proceed = (decision: Decision | null) =>
    follow(`/api/agent-runs/${state.runId}/continue`, { decision }, false);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Application</CardTitle>
        <CardDescription>
          A tailored CV and a cover letter for this job. Nothing is saved until you approve.
          {state.cost && state.phase !== "working" ? ` · $${Number(state.cost).toFixed(4)}` : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4 text-sm">
        <Body state={state} onStart={start} onProceed={proceed} />
      </CardContent>
    </Card>
  );
}

function Body({
  state,
  onStart,
  onProceed,
}: {
  state: ApplyState;
  onStart: () => void;
  onProceed: (decision: Decision | null) => void;
}) {
  switch (state.phase) {
    case "loading":
      return <p className="text-muted-foreground">Loading…</p>;
    case "idle":
      return (
        <div className="flex flex-col items-start gap-2">
          <p className="text-muted-foreground">
            The agent reads the ad and your CV, then drafts both documents with the strong model
            (about $0.05).
          </p>
          <Button onClick={onStart}>Prepare application</Button>
        </div>
      );
    default:
      return (
        <>
          <Steps steps={state.steps} current={state.phase === "working" ? state.current : null} />
          {state.phase === "approval" && <Approval drafts={state.drafts} onDecide={onProceed} />}
          {state.phase === "stopped" && (
            <div className="flex flex-col items-start gap-2">
              <p className="text-muted-foreground">
                The run stopped before it finished (the page was closed or the connection
                dropped).
              </p>
              <Button onClick={() => onProceed(null)}>Continue</Button>
            </div>
          )}
          {state.phase === "done" && (
            <Alert>
              <Check />
              <AlertTitle>
                {saved(state.steps)
                  ? "Saved to your tracker as ready to send"
                  : "Finished without saving"}
              </AlertTitle>
              <AlertDescription className="whitespace-pre-wrap">{state.message}</AlertDescription>
            </Alert>
          )}
          {state.phase === "error" && (
            <Alert variant="destructive">
              <AlertTitle>The agent stopped</AlertTitle>
              <AlertDescription className="flex flex-col items-start gap-3">
                <span>{state.error}</span>
                <Button size="sm" variant="outline" onClick={onStart}>
                  Start over
                </Button>
              </AlertDescription>
            </Alert>
          )}
        </>
      );
  }
}

function Steps({ steps, current }: { steps: AgentStep[]; current: string | null }) {
  return (
    <ol className="flex flex-col gap-1" aria-label="Agent steps">
      {steps.map((step, index) => (
        <li key={index} className="flex items-start gap-2">
          {step.ok ? (
            <Check className="mt-0.5 size-4 shrink-0 text-emerald-600" aria-label="done" />
          ) : isChangeRequest(step) ? (
            <RotateCcw className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
          ) : (
            <X className="mt-0.5 size-4 shrink-0 text-destructive" aria-label="not done" />
          )}
          <span>
            {stepText(step)}
            {!step.ok && (
              <span className="block text-xs text-muted-foreground">{reasonOf(step)}</span>
            )}
          </span>
        </li>
      ))}
      {/* aria-live: screen readers hear each new step as it starts */}
      <li aria-live="polite" className="flex items-center gap-2 text-muted-foreground">
        {current && (
          <>
            <LoaderCircle className="size-4 shrink-0 animate-spin" aria-hidden />
            {current}…
          </>
        )}
      </li>
    </ol>
  );
}

function saved(steps: AgentStep[]): boolean {
  return steps.some((step) => step.name === "save_application" && step.ok);
}

function stepText(step: AgentStep): string {
  if (isChangeRequest(step)) return "You asked for changes";
  return toolLabel(step.name);
}

/** A rejected save shows the user's reason; a tool error shows the error. */
function reasonOf(step: AgentStep): string {
  const reason = step.result.split("Their reason: ")[1];
  return reason ?? step.result.replace(/^Error: /, "");
}

function Approval({
  drafts,
  onDecide,
}: {
  drafts: Drafts;
  onDecide: (decision: Decision) => void;
}) {
  const [shown, setShown] = useState<"cv" | "letter">("letter");
  const [reason, setReason] = useState("");
  const text = drafts[shown];

  return (
    <section className="flex flex-col gap-3 border-t pt-4" aria-label="Drafts to approve">
      <div className="flex gap-1" role="group" aria-label="Draft to show">
        <Button
          size="sm"
          variant={shown === "letter" ? "default" : "outline"}
          aria-pressed={shown === "letter"}
          onClick={() => setShown("letter")}
        >
          Cover letter
        </Button>
        <Button
          size="sm"
          variant={shown === "cv" ? "default" : "outline"}
          aria-pressed={shown === "cv"}
          onClick={() => setShown("cv")}
        >
          Tailored CV
        </Button>
      </div>
      {/* Drafts are built from an untrusted ad: always plain text, never HTML */}
      <pre className="max-h-[32rem] overflow-y-auto rounded-lg border bg-muted/40 p-3 font-sans text-sm leading-relaxed whitespace-pre-wrap">
        {text ?? "No draft yet."}
      </pre>
      <p className="text-xs text-muted-foreground">
        Check every claim against your CV before approving: the automatic fact check isn&apos;t
        built yet.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => onDecide({ approved: true, reason: "" })}>Approve and save</Button>
      </div>
      <label className="flex flex-col gap-1.5">
        <span className="font-medium">Or ask for changes</span>
        <Textarea
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          maxLength={2000}
          placeholder="e.g. Shorter letter, about 150 words; mention the KMP app"
        />
      </label>
      <div>
        <Button
          variant="outline"
          disabled={!reason.trim()}
          onClick={() => onDecide({ approved: false, reason: reason.trim() })}
        >
          Request changes
        </Button>
      </div>
    </section>
  );
}

async function errorText(response: Response): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  return typeof body?.detail === "string" ? body.detail : `request failed (${response.status})`;
}
