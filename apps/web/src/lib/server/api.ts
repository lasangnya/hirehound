import "server-only"; // a build error if a Client Component ever imports this file

import { connection } from "next/server";

/**
 * Calls to the Hirehound API (FastAPI), made by the Next.js server only.
 *
 * The API token stays here, on the server: the browser talks to this Next.js
 * app, never to the API directly ("backend for frontend"). Not a NEXT_PUBLIC_
 * variable, so it's never put into the JavaScript sent to the browser.
 */

const DEFAULT_API_URL = "http://localhost:8000";

export class ApiConfigError extends Error {}

function config(): { url: string; token: string } {
  const token = process.env.HIREHOUND_API_TOKEN;
  if (!token) {
    throw new ApiConfigError("HIREHOUND_API_TOKEN is not set (add it to the repo's .env)");
  }
  return { url: process.env.HIREHOUND_API_URL ?? DEFAULT_API_URL, token };
}

/** fetch() against the API with the token added. Never cached: always live data. */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  // API data is per request: never call it while prerendering at build time
  // (the build has no token, and its answer would be frozen into the page)
  await connection();
  const { url, token } = config();
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  return fetch(`${url}${path}`, { ...init, headers, cache: "no-store" });
}
