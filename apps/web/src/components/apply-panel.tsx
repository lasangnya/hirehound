"use client";

import { Check, LoaderCircle, RotateCcw, ShieldCheck, TriangleAlert, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useReducer, useRef, useState } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import {
  applyReducer,
  initialApply,
  isChangeRequest,
  segments,
  toolLabel,
  unverified,
  unverifiedIn,
  type ApplyState,
} from "@/lib/agent-run";
import { cn } from "@/lib/utils";
import { readSse } from "@/lib/sse";
import type { AgentEvent, AgentRun, AgentStep, Checks, Drafts, FactCheck } from "@/lib/types";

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
          {state.phase === "approval" && <Approval drafts={state.drafts} checks={state.checks} onDecide={onProceed} />}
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
                {saved(state.steps) ? (
                  <>
                    Saved to your{" "}
                    <Link href="/applications" className="underline underline-offset-4">
                      tracker
                    </Link>{" "}
                    as ready to send
                  </>
                ) : (
                  "Finished without saving"
                )}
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

type DraftKind = "cv" | "letter";

const DRAFT_NAMES: Record<DraftKind, string> = { letter: "Cover letter", cv: "Tailored CV" };

function Approval({
  drafts,
  checks,
  onDecide,
}: {
  drafts: Drafts;
  checks: Checks;
  onDecide: (decision: Decision) => void;
}) {
  const [shown, setShown] = useState<DraftKind>("letter");
  const [selected, setSelected] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const text = drafts[shown];
  const check = checks[shown];
  const open = unverified(drafts, checks);

  function show(kind: DraftKind) {
    setShown(kind);
    setSelected(null);
  }

  return (
    <section className="flex flex-col gap-3 border-t pt-4" aria-label="Drafts to approve">
      <div className="flex gap-1" role="group" aria-label="Draft to show">
        {(["letter", "cv"] as const).map((kind) => {
          const flagged = unverifiedIn(kind, drafts, checks);
          return (
            <Button
              key={kind}
              size="sm"
              variant={shown === kind ? "default" : "outline"}
              aria-pressed={shown === kind}
              onClick={() => show(kind)}
            >
              {DRAFT_NAMES[kind]}
              {flagged > 0 && <Badge variant="secondary">{flagged} to check</Badge>}
            </Button>
          );
        })}
      </div>
      <CheckSummary check={check} hasDraft={text !== null} />
      {text === null ? (
        <p className="text-muted-foreground">No draft yet.</p>
      ) : (
        <DraftText text={text} check={check} selected={selected} onSelect={setSelected} />
      )}
      <Evidence check={check} selected={selected} />
      <div className="flex flex-col items-start gap-1.5">
        <Button onClick={() => onDecide({ approved: true, reason: "" })}>
          {open > 0
            ? `Approve with ${open} unverified claim${open === 1 ? "" : "s"}`
            : "Approve and save"}
        </Button>
        {open > 0 && (
          <p className="text-xs text-muted-foreground">
            The check can be wrong: you know your CV best. Or ask for changes below.
          </p>
        )}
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

function CheckSummary({ check, hasDraft }: { check: FactCheck | undefined; hasDraft: boolean }) {
  if (!hasDraft) return null;
  if (!check || check.error) {
    return (
      <p className="flex items-start gap-2 text-amber-700 dark:text-amber-400">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
        Not fact-checked{check?.error ? ` (${check.error})` : ""}: check every claim yourself.
      </p>
    );
  }
  const claims = check.units.filter((u) => u.verdict !== "no_claim").length;
  const flagged = check.units.filter((u) => u.verdict === "unsupported").length;
  if (flagged === 0) {
    return (
      <p className="flex items-start gap-2 text-muted-foreground">
        <ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-600" aria-hidden />
        All {claims} claims are backed by your CV. Point at a sentence to see the CV lines behind
        it.
      </p>
    );
  }
  return (
    <p className="flex items-start gap-2 text-amber-700 dark:text-amber-400">
      <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
      {flagged} of {claims} claims aren&apos;t backed by your CV: they&apos;re highlighted.
    </p>
  );
}

/** The draft as plain text (it's built from an untrusted ad: never HTML), with
 * its checked sentences marked. Claims can be pointed at or focused. */
function DraftText({
  text,
  check,
  selected,
  onSelect,
}: {
  text: string;
  check: FactCheck | undefined;
  selected: number | null;
  onSelect: (unit: number) => void;
}) {
  const units = check && !check.error ? check.units : [];
  return (
    <pre className="max-h-[32rem] overflow-y-auto rounded-lg border bg-muted/40 p-3 font-sans text-sm leading-relaxed whitespace-pre-wrap">
      {segments(text, units).map((part, index) => {
        const unit = part.unit === null ? null : units[part.unit];
        if (!unit || unit.verdict === "no_claim") return <span key={index}>{part.text}</span>;
        const active = part.unit === selected;
        const point = () => onSelect(part.unit as number);
        if (unit.verdict === "unsupported") {
          return (
            <mark
              key={index}
              tabIndex={0}
              aria-describedby="draft-evidence"
              onMouseEnter={point}
              onFocus={point}
              className={cn(
                "rounded-sm bg-amber-200/70 text-inherit outline-none dark:bg-amber-500/30",
                active && "ring-2 ring-amber-500",
              )}
            >
              {part.text}
            </mark>
          );
        }
        return (
          <span
            key={index}
            tabIndex={0}
            aria-describedby="draft-evidence"
            onMouseEnter={point}
            onFocus={point}
            className={cn(
              "rounded-sm outline-none hover:bg-emerald-100/60 focus-visible:bg-emerald-100/60 dark:hover:bg-emerald-500/20",
              active && "bg-emerald-100/60 dark:bg-emerald-500/20",
            )}
          >
            {part.text}
          </span>
        );
      })}
    </pre>
  );
}

/** What backs the sentence pointed at, or why nothing does. */
function Evidence({ check, selected }: { check: FactCheck | undefined; selected: number | null }) {
  const unit = selected === null ? null : check?.units[selected];
  return (
    <div id="draft-evidence" aria-live="polite" className="min-h-5 text-xs">
      {unit?.verdict === "unsupported" && (
        <p className="text-amber-700 dark:text-amber-400">
          <span className="font-medium">Not in your CV: </span>
          {unit.reason}
        </p>
      )}
      {unit?.verdict === "supported" && (
        <div className="text-muted-foreground">
          <span className="font-medium uppercase">Your CV: </span>
          {unit.cv_quotes.map((quote, index) => (
            <q key={index} className="mr-2">
              {quote}
            </q>
          ))}
        </div>
      )}
    </div>
  );
}

async function errorText(response: Response): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  return typeof body?.detail === "string" ? body.detail : `request failed (${response.status})`;
}
