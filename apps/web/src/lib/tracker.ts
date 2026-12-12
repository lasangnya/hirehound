import type { Application, ApplicationStatus } from "./types";

/** The statuses in the order an application moves through them. */
export const STATUSES: readonly { value: ApplicationStatus; label: string }[] = [
  { value: "ready", label: "Ready to send" },
  { value: "applied", label: "Applied" },
  { value: "interview", label: "Interview" },
  { value: "offer", label: "Offer" },
  { value: "rejected", label: "Rejected" },
  { value: "withdrawn", label: "Withdrawn" },
];

export function statusLabel(status: ApplicationStatus): string {
  return STATUSES.find((s) => s.value === status)?.label ?? status;
}

function isStatus(value: unknown): value is ApplicationStatus {
  return STATUSES.some((s) => s.value === value);
}

/** The tracker's sections: what to do next first, finished ones last. */
export const GROUPS = [
  { id: "to-send", title: "To send", statuses: ["ready"] },
  { id: "in-progress", title: "In progress", statuses: ["applied", "interview", "offer"] },
  { id: "closed", title: "Closed", statuses: ["rejected", "withdrawn"] },
] as const satisfies readonly { id: string; title: string; statuses: ApplicationStatus[] }[];

export type GroupId = (typeof GROUPS)[number]["id"];

/** Applications by section, in the API's order (most recently changed first). */
export function groupApplications(rows: Application[]): Record<GroupId, Application[]> {
  const groups: Record<GroupId, Application[]> = { "to-send": [], "in-progress": [], closed: [] };
  for (const row of rows) {
    const group = GROUPS.find((g) => (g.statuses as readonly string[]).includes(row.status));
    if (group) groups[group.id].push(row);
  }
  return groups;
}

/** "2026-12-03" → "3 Dec 2026". Parsed as a calendar date, so no time zone can shift it. */
export function formatDay(day: string): string {
  const [year, month, date] = day.split("-").map(Number);
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(year, month - 1, date)));
}

export const NOTES_MAX = 2000;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export interface ApplicationPatch {
  status?: ApplicationStatus;
  applied_on?: string;
  notes?: string | null;
}

/**
 * A form's fields → the API's PATCH body, or an error message. Only fields
 * the form has are sent (the list's status menu has no notes field, so it
 * leaves the notes alone). The form data comes from the browser, so nothing
 * is trusted: unknown statuses, odd dates and over-long notes are refused.
 */
export function toPatch(form: FormData): ApplicationPatch | { error: string } {
  const patch: ApplicationPatch = {};

  const status = form.get("status");
  if (status !== null) {
    if (!isStatus(status)) return { error: "Unknown status." };
    patch.status = status;
  }

  // Empty means "leave it": the API sets today when an application is marked
  // applied, and a ready one has no date (the API clears it)
  const day = form.get("applied_on");
  if (typeof day === "string" && day !== "" && patch.status !== "ready") {
    if (!DAY.test(day)) return { error: "The applied date isn't a date." };
    patch.applied_on = day;
  }

  const notes = form.get("notes");
  if (notes !== null) {
    if (typeof notes !== "string") return { error: "Notes must be text." };
    if (notes.length > NOTES_MAX) return { error: `Notes can be ${NOTES_MAX} characters at most.` };
    patch.notes = notes.trim() || null;
  }

  return patch;
}

/** "Example GmbH", "cover-letter" → "example-gmbh-cover-letter.md" */
export function documentFilename(company: string, what: string): string {
  const slug = company
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return `${slug || "application"}-${what}.md`;
}
