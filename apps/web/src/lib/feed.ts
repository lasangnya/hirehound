/**
 * The job feed's state: built from /matches events, kept sorted by fit.
 * Pure functions, so the logic is tested without a browser (feed.test.ts).
 */

import type { FilteredJob, Job, MatchEvent } from "./types";

export type FeedStatus = "idle" | "loading" | "streaming" | "done" | "error";

export interface FeedState {
  status: FeedStatus;
  jobs: Job[];
  failed: Record<string, string>; // job_id -> why its verdict failed
  hidden: FilteredJob[];
  cost: string | null;
  error: string | null;
}

export const initialFeed: FeedState = {
  status: "idle",
  jobs: [],
  failed: {},
  hidden: [],
  cost: null,
  error: null,
};

export type FeedAction =
  | { type: "start" }
  | { type: "event"; event: MatchEvent }
  | { type: "fail"; message: string };

export function feedReducer(state: FeedState, action: FeedAction): FeedState {
  switch (action.type) {
    case "start":
      return { ...initialFeed, status: "loading" };
    case "fail":
      return { ...state, status: "error", error: action.message };
    case "event":
      return applyEvent(state, action.event);
  }
}

function applyEvent(state: FeedState, event: MatchEvent): FeedState {
  switch (event.event) {
    case "job":
      return { ...state, status: "streaming", jobs: sortByFit([...state.jobs, event.data]) };
    case "filtered":
      return { ...state, status: "streaming", hidden: event.data };
    case "verdict": {
      const { job_id, verdict } = event.data;
      const jobs = state.jobs.map((job) => (job.job_id === job_id ? { ...job, verdict } : job));
      return { ...state, jobs: sortByFit(jobs) };
    }
    case "verdict_failed":
      return { ...state, failed: { ...state.failed, [event.data.job_id]: event.data.error } };
    case "done":
      return { ...state, status: "done", cost: event.data.cost_usd };
    case "error":
      return { ...state, status: "error", error: event.data.message };
  }
}

/**
 * Best fit first. A job's fit is its verdict score, the careful judgement, or
 * its reranker score until the verdict arrives. Ties keep the search rank.
 */
export function sortByFit(jobs: Job[]): Job[] {
  return [...jobs].sort((a, b) => fit(b) - fit(a) || a.rank - b.rank);
}

export function fit(job: Job): number {
  return job.verdict?.score ?? job.rerank_score ?? -1;
}
