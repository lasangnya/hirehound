import type { Block, Highlight } from "./types";

export interface Segment {
  start: number; // offset into the full text
  text: string;
  highlight: Highlight | null;
}

/** When quotes overlap, the more important mark wins: a missing must-have is
 * what you most need to see, then what you match, then nice-to-haves. */
function weight(h: Highlight): number {
  if (h.kind === "missing") return h.importance === "must" ? 3 : 1;
  return 2;
}

/**
 * One block of the ad cut into plain and highlighted pieces. A quote can run
 * across several blocks (a requirement over two bullet lines): each block
 * shows its own part of it.
 */
export function segments(text: string, block: Block, highlights: Highlight[]): Segment[] {
  const inBlock = highlights.filter((h) => h.start < block.end && h.end > block.start);
  const cuts = new Set([block.start, block.end]);
  for (const h of inBlock) {
    cuts.add(Math.max(h.start, block.start));
    cuts.add(Math.min(h.end, block.end));
  }
  const points = [...cuts].sort((a, b) => a - b);

  const result: Segment[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const [from, to] = [points[i], points[i + 1]];
    const covering = inBlock
      .filter((h) => h.start <= from && h.end >= to)
      .sort((a, b) => weight(b) - weight(a))[0];
    const highlight = covering ?? null;
    const last = result.at(-1);
    if (last && last.highlight === highlight) {
      last.text += text.slice(from, to); // same mark continues: one piece
    } else {
      result.push({ start: from, text: text.slice(from, to), highlight });
    }
  }
  return result;
}

/** A stable key for one verdict item, shared by its list entry and its mark. */
export function itemKey(kind: Highlight["kind"], index: number): string {
  return `${kind}-${index}`;
}
