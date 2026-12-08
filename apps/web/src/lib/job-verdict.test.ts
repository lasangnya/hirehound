import { describe, expect, it } from "vitest";

import { initialVerdict, verdictReducer, type VerdictState } from "./job-verdict";
import type { JobVerdictEvent, Verdict } from "./types";

const VERDICT: Verdict = {
  score: 82,
  summary: "Strong match.",
  matched: [],
  missing: [],
  dropped: [],
  model: "gpt-6-luna",
  cached: false,
};

const run = (events: JobVerdictEvent[]): VerdictState =>
  events.reduce((state, event) => verdictReducer(state, { type: "event", event }), initialVerdict);

describe("verdictReducer", () => {
  it("goes from checking to done with the verdict and its cost", () => {
    const state = run([
      { event: "status", data: { message: "Asking the model…" } },
      { event: "verdict", data: { verdict: VERDICT, highlights: [] } },
      { event: "done", data: { cost_usd: "0.0012" } },
    ]);
    expect(state.status).toBe("done");
    expect(state.verdict?.score).toBe(82);
    expect(state.cost).toBe("0.0012");
    expect(state.message).toBeNull();
  });

  it("keeps the error message", () => {
    const state = run([{ event: "error", data: { message: "BudgetExceededError: used up" } }]);
    expect(state).toMatchObject({ status: "error", error: "BudgetExceededError: used up" });
  });

  it("starts over on retry", () => {
    const failed = verdictReducer(initialVerdict, { type: "fail", message: "lost" });
    expect(verdictReducer(failed, { type: "start" })).toEqual(initialVerdict);
  });
});
