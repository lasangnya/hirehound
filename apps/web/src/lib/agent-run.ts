import type { AgentEvent, AgentRun, AgentStep, Checks, CheckedUnit, Drafts } from "./types";

/**
 * The apply panel on a job page: the job's newest agent run, built from the
 * saved state (GET .../agent-runs/latest) and then from stream events.
 *
 * Phases:
 *   loading   asking the API for the newest run
 *   idle      no run yet for this job
 *   working   a stream is open: the agent is doing something
 *   approval  paused: the drafts wait for the user's decision
 *   stopped   the run didn't finish (page closed, connection lost): can continue
 *   done      finished; the agent's last message is shown
 *   error     the run failed, or a request did: can start over
 */
export type ApplyPhase = "loading" | "idle" | "working" | "approval" | "stopped" | "done" | "error";

export interface ApplyState {
  phase: ApplyPhase;
  runId: string | null;
  steps: AgentStep[];
  current: string | null; // what's happening right now, e.g. "Writing the cover letter"
  drafts: Drafts;
  checks: Checks;
  message: string | null;
  error: string | null;
  cost: string | null;
}

const NO_DRAFTS: Drafts = { cv: null, letter: null };

export const initialApply: ApplyState = {
  phase: "loading",
  runId: null,
  steps: [],
  current: null,
  drafts: NO_DRAFTS,
  checks: {},
  message: null,
  error: null,
  cost: null,
};

/** What a tool does, for the step list and the "now" line. */
export const TOOL_LABELS: Record<string, string> = {
  get_job: "Reading the job ad",
  get_profile: "Reading your CV",
  tailor_cv: "Writing the tailored CV",
  draft_cover_letter: "Writing the cover letter",
  save_application: "Saving to the tracker",
};

export function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? name;
}

/** A save the user didn't approve: their request for changes, not a failure. */
export function isChangeRequest(step: AgentStep): boolean {
  return step.name === "save_application" && !step.ok;
}

export type ApplyAction =
  | { type: "loaded"; run: AgentRun | null }
  | { type: "begin"; fresh: boolean } // a stream opens; fresh: a new run
  | { type: "event"; event: AgentEvent }
  | { type: "ended" } // the stream closed
  | { type: "fail"; message: string };

export function fromRun(run: AgentRun): ApplyState {
  const phase: Record<AgentRun["status"], ApplyPhase> = {
    running: "stopped", // nobody is streaming it now (the page just loaded)
    awaiting_approval: "approval",
    done: "done",
    failed: "error",
  };
  return {
    phase: phase[run.status],
    runId: run.run_id,
    steps: run.steps,
    current: null,
    drafts: run.drafts,
    checks: run.checks,
    message: run.message,
    error: run.error,
    cost: run.cost_usd,
  };
}

export function applyReducer(state: ApplyState, action: ApplyAction): ApplyState {
  switch (action.type) {
    case "loaded":
      return action.run ? fromRun(action.run) : { ...initialApply, phase: "idle" };
    case "begin":
      return action.fresh
        ? { ...initialApply, phase: "working", current: "Starting" }
        : { ...state, phase: "working", current: "Continuing", error: null };
    case "fail":
      return { ...state, phase: "error", current: null, error: action.message };
    case "ended":
      // Closed without done, error or approval: the run stopped part-way
      return state.phase === "working" ? { ...state, phase: "stopped", current: null } : state;
    case "event":
      return onEvent(state, action.event);
  }
}

function onEvent(state: ApplyState, event: AgentEvent): ApplyState {
  switch (event.event) {
    case "run":
      return { ...state, runId: event.data.run_id };
    case "thinking":
      return { ...state, current: "Deciding the next step" };
    case "tool_started":
      return { ...state, current: toolLabel(event.data.name) };
    case "tool":
      return { ...state, steps: [...state.steps, event.data] };
    case "approval":
      return {
        ...state,
        phase: "approval",
        current: null,
        drafts: event.data.drafts,
        checks: event.data.checks,
        cost: event.data.cost_usd,
      };
    case "done":
      return {
        ...state,
        phase: "done",
        current: null,
        message: event.data.message,
        cost: event.data.cost_usd,
      };
    case "error":
      return {
        ...state,
        phase: "error",
        current: null,
        error: event.data.message,
        cost: event.data.cost_usd ?? state.cost,
      };
  }
}

/** A piece of a draft for display: plain text, or one checked unit of it. */
export interface Segment {
  text: string;
  unit: number | null; // index into the check's units
}

/**
 * The draft cut at its checked units, in order, so each unit can be marked.
 * Units come from the API with offsets into exactly this text; one that
 * doesn't fit (overlap, out of range) is shown as plain text, never dropped.
 */
export function segments(text: string, units: CheckedUnit[]): Segment[] {
  const parts: Segment[] = [];
  let at = 0;
  const ordered = units.map((unit, index) => ({ unit, index })).sort((a, b) => a.unit.start - b.unit.start);
  for (const { unit, index } of ordered) {
    if (unit.start < at || unit.end > text.length || unit.end <= unit.start) continue;
    if (unit.start > at) parts.push({ text: text.slice(at, unit.start), unit: null });
    parts.push({ text: text.slice(unit.start, unit.end), unit: index });
    at = unit.end;
  }
  if (at < text.length) parts.push({ text: text.slice(at), unit: null });
  return parts;
}

/** Claims in one draft the user should look at before approving: its
 * unsupported ones, or 1 if its check failed or is missing. */
export function unverifiedIn(kind: "cv" | "letter", drafts: Drafts, checks: Checks): number {
  if (!drafts[kind]) return 0;
  const check = checks[kind];
  if (!check || check.error) return 1;
  return check.units.filter((u) => u.verdict === "unsupported").length;
}

/** The same, for both drafts. */
export function unverified(drafts: Drafts, checks: Checks): number {
  return unverifiedIn("cv", drafts, checks) + unverifiedIn("letter", drafts, checks);
}
