import { describe, expect, it } from "vitest";

import { applyReducer, initialApply, type ApplyAction, type ApplyState } from "./agent-run";
import type { AgentEvent, AgentRun, AgentStep } from "./types";

const step = (name: string, ok = true): AgentStep => ({ name, arguments: {}, ok, result: "…" });
const drafts = { cv: "# Sam Doe", letter: "Dear team" };

const play = (actions: ApplyAction[], from: ApplyState = initialApply): ApplyState =>
  actions.reduce(applyReducer, from);
const events = (list: AgentEvent[]): ApplyAction[] =>
  list.map((event) => ({ type: "event", event }));

function savedRun(overrides: Partial<AgentRun>): AgentRun {
  return {
    run_id: "r1",
    job_id: "j1",
    status: "running",
    steps: [],
    drafts: { cv: null, letter: null },
    pending_tool: null,
    message: null,
    error: null,
    cost_usd: "0.01",
    created_at: "2026-12-11T10:00:00Z",
    ...overrides,
  };
}

describe("applyReducer", () => {
  it("follows a new run to the approval pause", () => {
    const state = play([
      { type: "begin", fresh: true },
      ...events([
        { event: "run", data: { run_id: "r1" } },
        { event: "thinking", data: { step: 1 } },
        { event: "tool_started", data: { name: "tailor_cv", arguments: {} } },
      ]),
    ]);
    expect(state).toMatchObject({ phase: "working", runId: "r1", current: "Writing the tailored CV" });

    const paused = play(
      events([
        { event: "tool", data: step("tailor_cv") },
        { event: "approval", data: { tool: "save_application", drafts, cost_usd: "0.0357" } },
      ]),
      state,
    );
    expect(paused).toMatchObject({ phase: "approval", current: null, drafts, cost: "0.0357" });
    expect(paused.steps.map((s) => s.name)).toEqual(["tailor_cv"]);
  });

  it("keeps the steps when continuing, and finishes with the message and cost", () => {
    const paused = applyReducer(initialApply, {
      type: "loaded",
      run: savedRun({ status: "awaiting_approval", steps: [step("get_job")], drafts }),
    });
    const state = play(
      [
        { type: "begin", fresh: false },
        ...events([
          { event: "tool", data: step("save_application") },
          { event: "done", data: { message: "All set.", cost_usd: "0.0462" } },
        ]),
      ],
      paused,
    );
    expect(state).toMatchObject({ phase: "done", message: "All set.", cost: "0.0462" });
    expect(state.steps.map((s) => s.name)).toEqual(["get_job", "save_application"]);
  });

  it("marks a stream that closed part-way as stopped, so it can continue", () => {
    const state = play([{ type: "begin", fresh: true }, { type: "ended" }]);
    expect(state.phase).toBe("stopped");
    // After a pause or the end, closing the stream changes nothing
    const done = play(events([{ event: "done", data: { message: "ok", cost_usd: "0" } }]), state);
    expect(applyReducer(done, { type: "ended" }).phase).toBe("done");
  });

  it("shows a saved run as it was left", () => {
    expect(applyReducer(initialApply, { type: "loaded", run: null }).phase).toBe("idle");
    const loaded = (status: AgentRun["status"]) =>
      applyReducer(initialApply, { type: "loaded", run: savedRun({ status }) }).phase;
    expect(loaded("running")).toBe("stopped");
    expect(loaded("awaiting_approval")).toBe("approval");
    expect(loaded("failed")).toBe("error");
  });

  it("keeps the error and the cost spent so far", () => {
    const state = play([
      { type: "begin", fresh: true },
      ...events([{ event: "error", data: { message: "stopped: step limit (12) reached", cost_usd: "0.21" } }]),
    ]);
    expect(state).toMatchObject({ phase: "error", error: "stopped: step limit (12) reached", cost: "0.21" });
  });
});
