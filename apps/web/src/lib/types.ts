/**
 * The /matches event payloads. Mirrors the Pydantic models in
 * apps/api/src/api/routes/matches.py: change both together.
 */

export type ChunkSection =
  | "overview"
  | "responsibilities"
  | "requirements"
  | "nice_to_have"
  | "benefits"
  | "about"
  | "other";

export interface Evidence {
  query: string;
  method: "vector" | "keyword";
  section: ChunkSection;
  content: string;
}

export interface MatchedRequirement {
  requirement: string;
  ad_quote: string;
  cv_quote: string;
}

export interface MissingRequirement {
  requirement: string;
  ad_quote: string;
  importance: "must" | "nice";
}

export interface Verdict {
  score: number;
  summary: string;
  matched: MatchedRequirement[];
  missing: MissingRequirement[];
  dropped: string[];
  model: string;
  cached: boolean;
}

export interface Job {
  rank: number;
  job_id: string;
  title: string;
  company: string;
  location: string;
  url: string;
  language: string | null;
  search_score: number;
  rerank_score: number | null;
  evidence: Evidence[];
  other_locations: string[];
  verdict: Verdict | null;
}

export interface FilteredJob {
  job_id: string;
  title: string;
  company: string;
  reasons: { rule: "german" | "years" | "location"; detail: string; quote: string | null }[];
}

export interface Done {
  jobs: number;
  hidden: number;
  verdicts_computed: number;
  verdicts_failed: number;
  cost_usd: string; // a decimal, sent as a string so no precision is lost
}

export type MatchEvent =
  | { event: "job"; data: Job }
  | { event: "filtered"; data: FilteredJob[] }
  | { event: "verdict"; data: { job_id: string; verdict: Verdict } }
  | { event: "verdict_failed"; data: { job_id: string; error: string } }
  | { event: "done"; data: Done }
  | { event: "error"; data: { message: string } };
