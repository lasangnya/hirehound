import { itemKey, segments } from "@/lib/highlight";
import type { Block, Highlight, JobDetail } from "@/lib/types";
import { cn } from "@/lib/utils";

const MARK = {
  matched: "bg-emerald-100 text-emerald-950 dark:bg-emerald-500/25 dark:text-emerald-50",
  must: "bg-rose-100 text-rose-950 dark:bg-rose-500/25 dark:text-rose-50",
  nice: "bg-amber-100 text-amber-950 dark:bg-amber-500/25 dark:text-amber-50",
};

function markClass(h: Highlight): string {
  if (h.kind === "matched") return MARK.matched;
  return h.importance === "must" ? MARK.must : MARK.nice;
}

type Group = { list: false; block: Block } | { list: true; blocks: Block[] };

/** Consecutive bullet lines become one list. */
function groups(blocks: Block[]): Group[] {
  const result: Group[] = [];
  for (const block of blocks) {
    const last = result.at(-1);
    if (block.kind === "bullet" && last?.list) last.blocks.push(block);
    else if (block.kind === "bullet") result.push({ list: true, blocks: [block] });
    else result.push({ list: false, block });
  }
  return result;
}

/**
 * The job ad with the verdict's quotes marked. Ad text is untrusted: it comes
 * from the API as plain text, and React escapes every string it renders, so
 * nothing in an ad can become HTML or script here.
 */
export function AdText({
  job,
  highlights,
  active,
}: {
  job: JobDetail;
  highlights: Highlight[];
  active: string | null; // itemKey of the verdict item being pointed at
}) {
  const withId = new Set<string>(); // the first piece of each quote gets the scroll target id

  function content(block: Block) {
    return segments(job.text, block, highlights).map((piece) => {
      if (!piece.highlight) return <span key={piece.start}>{piece.text}</span>;
      const key = itemKey(piece.highlight.kind, piece.highlight.index);
      const id = withId.has(key) ? undefined : `hl-${key}`;
      withId.add(key);
      return (
        <mark
          key={piece.start}
          id={id}
          className={cn(
            "scroll-mt-24 rounded-sm box-decoration-clone transition-shadow",
            markClass(piece.highlight),
            active === key && "ring-2 ring-ring",
          )}
        >
          {piece.text}
        </mark>
      );
    });
  }

  return (
    <div className="flex flex-col gap-3 text-sm leading-relaxed">
      {groups(job.blocks).map((group) =>
        group.list ? (
          <ul key={group.blocks[0].start} className="ml-5 flex list-disc flex-col gap-1">
            {group.blocks.map((block) => (
              <li key={block.start}>{content(block)}</li>
            ))}
          </ul>
        ) : group.block.kind === "heading" ? (
          <h2 key={group.block.start} className="mt-3 text-base font-semibold first:mt-0">
            {content(group.block)}
          </h2>
        ) : (
          <p key={group.block.start}>{content(group.block)}</p>
        ),
      )}
    </div>
  );
}

export function Legend() {
  return (
    <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
      <span>
        <mark className={cn("rounded-sm px-1", MARK.matched)}>you match</mark>
      </span>
      <span>
        <mark className={cn("rounded-sm px-1", MARK.must)}>missing must-have</mark>
      </span>
      <span>
        <mark className={cn("rounded-sm px-1", MARK.nice)}>missing nice-to-have</mark>
      </span>
    </p>
  );
}
