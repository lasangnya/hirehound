import { describe, expect, it } from "vitest";

import { documentFilename, formatDay, groupApplications, NOTES_MAX, toPatch } from "./tracker";
import type { Application, ApplicationStatus } from "./types";

function form(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
}

function row(id: string, status: ApplicationStatus): Application {
  return {
    id,
    job_id: `job-${id}`,
    title: `Job ${id}`,
    company: "Example GmbH",
    location: "Berlin",
    url: `https://example.com/${id}`,
    score: 80,
    status,
    applied_on: null,
    notes: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
  };
}

describe("toPatch", () => {
  it("sends only the fields the form has", () => {
    expect(toPatch(form({ status: "applied" }))).toEqual({ status: "applied" });
  });

  it("sends a date and trimmed notes, and empty notes as null", () => {
    expect(
      toPatch(form({ status: "interview", applied_on: "2026-12-03", notes: "  Call Tue " })),
    ).toEqual({ status: "interview", applied_on: "2026-12-03", notes: "Call Tue" });
    expect(toPatch(form({ notes: "   " }))).toEqual({ notes: null });
  });

  it("leaves the date out when it's empty or the application is back to ready", () => {
    expect(toPatch(form({ status: "applied", applied_on: "" }))).toEqual({ status: "applied" });
    expect(toPatch(form({ status: "ready", applied_on: "2026-12-03" }))).toEqual({
      status: "ready",
    });
  });

  it("refuses what the browser shouldn't send", () => {
    expect(toPatch(form({ status: "hired" }))).toHaveProperty("error");
    expect(toPatch(form({ status: "applied", applied_on: "3.12.2026" }))).toHaveProperty("error");
    expect(toPatch(form({ notes: "x".repeat(NOTES_MAX + 1) }))).toHaveProperty("error");
  });
});

describe("groupApplications", () => {
  it("puts each status in its section, keeping the order", () => {
    const groups = groupApplications([
      row("a", "interview"),
      row("b", "ready"),
      row("c", "rejected"),
      row("d", "applied"),
      row("e", "withdrawn"),
    ]);
    expect(groups["to-send"].map((r) => r.id)).toEqual(["b"]);
    expect(groups["in-progress"].map((r) => r.id)).toEqual(["a", "d"]);
    expect(groups.closed.map((r) => r.id)).toEqual(["c", "e"]);
  });
});

describe("formatDay", () => {
  it("shows a calendar date without shifting it", () => {
    expect(formatDay("2026-12-03")).toBe("3 Dec 2026");
    expect(formatDay("2026-01-01")).toBe("1 Jan 2026");
  });
});

describe("documentFilename", () => {
  it("makes a safe file name from the company", () => {
    expect(documentFilename("Müller & Söhne GmbH", "cover-letter")).toBe(
      "muller-sohne-gmbh-cover-letter.md",
    );
    expect(documentFilename("../", "cv")).toBe("application-cv.md");
  });
});
