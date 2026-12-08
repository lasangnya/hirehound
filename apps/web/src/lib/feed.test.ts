import { describe, expect, it } from "vitest";

import { feedReducer, initialFeed, type FeedState } from "./feed";
import type { Job, Verdict } from "./types";

function job(id: string, rank: number, rerank: number | null): Job {
  return {
    rank,
    job_id: id,
    title: `Job ${id}`,
    company: "Example GmbH",
    location: "Berlin",
    url: `https://example.com/${id}`,
    language: "en",
    search_score: 0.06,
    rerank_score: rerank,
    evidence: [],
    other_locations: [],
    verdict: null,
  };
}

function verdict(score: number): Verdict {
  return { score, summary: "", matched: [], missing: [], dropped: [], model: "m", cached: false };
}

function run(...events: Parameters<typeof feedReducer>[1][]): FeedState {
  return events.reduce(feedReducer, feedReducer(initialFeed, { type: "start" }));
}

describe("feedReducer", () => {
  it("orders by reranker score until verdicts arrive, then by fit", () => {
    const state = run(
      { type: "event", event: { event: "job", data: job("a", 1, 68) } },
      { type: "event", event: { event: "job", data: job("b", 2, 38) } },
      { type: "event", event: { event: "verdict", data: { job_id: "b", verdict: verdict(58) } } },
      { type: "event", event: { event: "verdict", data: { job_id: "a", verdict: verdict(48) } } },
    );

    expect(state.jobs.map((j) => j.job_id)).toEqual(["b", "a"]);
    expect(state.status).toBe("streaming");
  });

  it("a job with a verdict and one still waiting compare by their best known score", () => {
    const state = run(
      { type: "event", event: { event: "job", data: job("a", 1, 50) } },
      { type: "event", event: { event: "job", data: job("b", 2, 40) } },
      { type: "event", event: { event: "verdict", data: { job_id: "b", verdict: verdict(70) } } },
    );

    expect(state.jobs.map((j) => j.job_id)).toEqual(["b", "a"]);
  });

  it("records failures, hidden jobs, the end and errors", () => {
    let state = run(
      { type: "event", event: { event: "job", data: job("a", 1, 50) } },
      { type: "event", event: { event: "filtered", data: [] } },
      { type: "event", event: { event: "verdict_failed", data: { job_id: "a", error: "503" } } },
      {
        type: "event",
        event: {
          event: "done",
          data: { jobs: 1, hidden: 0, verdicts_computed: 0, verdicts_failed: 1, cost_usd: "0.001" },
        },
      },
    );
    expect(state.failed).toEqual({ a: "503" });
    expect([state.status, state.cost]).toEqual(["done", "0.001"]);

    state = feedReducer(state, { type: "event", event: { event: "error", data: { message: "budget" } } });
    expect([state.status, state.error]).toEqual(["error", "budget"]);
  });
});
