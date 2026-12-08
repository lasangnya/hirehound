import type { Highlight, JobVerdictEvent, Verdict } from "./types";

/** The verdict panel on a job page, driven by the /jobs/{id}/verdict events. */
export interface VerdictState {
  status: "loading" | "checking" | "done" | "error";
  message: string | null; // from a `status` event, e.g. "Asking the model…"
  verdict: Verdict | null;
  highlights: Highlight[];
  cost: string | null;
  error: string | null;
}

export const initialVerdict: VerdictState = {
  status: "loading",
  message: null,
  verdict: null,
  highlights: [],
  cost: null,
  error: null,
};

export type VerdictAction =
  | { type: "start" }
  | { type: "event"; event: JobVerdictEvent }
  | { type: "fail"; message: string };

export function verdictReducer(state: VerdictState, action: VerdictAction): VerdictState {
  switch (action.type) {
    case "start":
      return initialVerdict;
    case "fail":
      return { ...state, status: "error", error: action.message };
    case "event": {
      const { event } = action;
      switch (event.event) {
        case "status":
          return { ...state, status: "checking", message: event.data.message };
        case "verdict":
          return { ...state, verdict: event.data.verdict, highlights: event.data.highlights };
        case "done":
          return { ...state, status: "done", message: null, cost: event.data.cost_usd };
        case "error":
          return { ...state, status: "error", error: event.data.message };
      }
    }
  }
}
