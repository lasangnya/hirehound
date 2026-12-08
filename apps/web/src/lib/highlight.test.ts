import { describe, expect, it } from "vitest";

import { segments } from "./highlight";
import type { Block, Highlight } from "./types";

const TEXT = "Your Profile\n5+ years of Kotlin and Go\nGo is a plus";
const PROFILE: Block = { kind: "heading", start: 0, end: 12 };
const KOTLIN: Block = { kind: "bullet", start: 13, end: 38 };
const GO: Block = { kind: "bullet", start: 39, end: 51 };

function mark(start: number, end: number, extra: Partial<Highlight> = {}): Highlight {
  return { start, end, kind: "matched", index: 0, importance: null, ...extra };
}

const shown = (block: Block, hs: Highlight[]) =>
  segments(TEXT, block, hs).map((s) => [s.text, s.highlight?.kind ?? null]);

describe("segments", () => {
  it("leaves a block without quotes as one plain piece", () => {
    expect(shown(PROFILE, [])).toEqual([["Your Profile", null]]);
  });

  it("cuts a block around a quote", () => {
    expect(shown(KOTLIN, [mark(13, 31)])).toEqual([
      ["5+ years of Kotlin", "matched"],
      [" and Go", null],
    ]);
  });

  it("splits a quote over two blocks into a part in each", () => {
    const across = mark(25, 51, { kind: "missing", importance: "nice" });
    expect(shown(KOTLIN, [across])).toEqual([
      ["5+ years of ", null],
      ["Kotlin and Go", "missing"],
    ]);
    expect(shown(GO, [across])).toEqual([["Go is a plus", "missing"]]);
  });

  it("shows a missing must-have over an overlapping match", () => {
    const must = mark(25, 38, { kind: "missing", importance: "must" });
    expect(shown(KOTLIN, [mark(13, 38), must])).toEqual([
      ["5+ years of ", "matched"],
      ["Kotlin and Go", "missing"],
    ]);
  });

  it("keeps the offsets of every piece", () => {
    const pieces = segments(TEXT, KOTLIN, [mark(25, 31)]);
    for (const piece of pieces) {
      expect(TEXT.slice(piece.start, piece.start + piece.text.length)).toBe(piece.text);
    }
  });
});
