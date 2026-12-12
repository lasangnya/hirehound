"use server";

import { refresh } from "next/cache";

import { isJobId } from "@/lib/job-id";
import { ApiConfigError, apiFetch } from "@/lib/server/api";
import { toPatch } from "@/lib/tracker";

export type SaveState = { error: string | null; savedAt: number | null };

/**
 * Saves a tracker form (status, applied date, notes) through the API.
 *
 * A Server Action: the form posts straight to this function, which runs on
 * the server (so the API token stays here). It's still a public POST
 * endpoint, reachable without the form, so the id and every field are
 * checked here as in the route handlers. Like them, it doesn't ask who is
 * calling: the web app is single-user and has no login of its own yet.
 *
 * The signature fits useActionState: (previous state, form data) → new state.
 * After a save, refresh() re-renders the page on the server with the new data.
 */
export async function saveApplication(
  id: string,
  _previous: SaveState,
  form: FormData,
): Promise<SaveState> {
  // Application ids are UUIDs too: the same check keeps path tricks away from the API
  if (!isJobId(id)) return { error: "No application with this id.", savedAt: null };
  const patch = toPatch(form);
  if ("error" in patch) return { error: patch.error, savedAt: null };

  let response: Response;
  try {
    response = await apiFetch(`/applications/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
  } catch (error) {
    const message =
      error instanceof ApiConfigError ? error.message : "The Hirehound API isn't reachable.";
    return { error: message, savedAt: null };
  }
  if (!response.ok) return { error: await errorMessage(response), savedAt: null };

  refresh();
  return { error: null, savedAt: Date.now() };
}

/** FastAPI's `detail`: a string, or a list of validation errors with a `msg` each. */
async function errorMessage(response: Response): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((d: { msg?: unknown }) => d?.msg).filter((m) => typeof m === "string");
    if (messages.length) return messages.join("; ");
  }
  return `The API answered ${response.status}.`;
}
