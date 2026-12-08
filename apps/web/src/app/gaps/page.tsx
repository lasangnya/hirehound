import Link from "next/link";
import { Suspense } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/server/api";
import type { GapReport, SkillGap } from "@/lib/types";

const TOP = 20;

/**
 * /gaps: the skills your best matches ask for that your CV doesn't show.
 * All Server Components: the report is fetched and rendered on the server,
 * and the job lists open with a native <details>, so no JavaScript is sent.
 * It counts verdicts already computed; the only LLM call merges skill names
 * never seen before (usually none, so usually free).
 */
export default function GapsPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-10">
      <header>
        <h1 className="text-2xl font-semibold">Skill gaps</h1>
        <p className="text-muted-foreground">
          What your best matches ask for that your CV doesn&apos;t show, most wanted first.
        </p>
      </header>
      <Suspense fallback={<GapsSkeleton />}>
        <Gaps />
      </Suspense>
    </main>
  );
}

async function Gaps() {
  const response = await apiFetch(`/skill-gaps?top=${TOP}`);
  if (response.status === 409) {
    return (
      <Alert>
        <AlertTitle>No CV yet</AlertTitle>
        <AlertDescription>Import your CV first: python -m api.cv.import_cv</AlertDescription>
      </Alert>
    );
  }
  if (!response.ok) throw new Error(`the API answered ${response.status}`);
  const report = (await response.json()) as GapReport;

  if (report.jobs === 0) {
    return (
      <p className="text-muted-foreground">
        No fit verdicts yet.{" "}
        <Link href="/" className="underline underline-offset-4">
          Find matches
        </Link>{" "}
        first; the gaps are counted from their verdicts.
      </p>
    );
  }

  // A skill one job asks for is no pattern, unless it's that job's only gap
  const isCommon = (gap: SkillGap) => gap.must + gap.nice > 1 || gap.unlocks > 0;
  const common = report.gaps.filter(isCommon);
  const once = report.gaps.filter((gap) => !isCommon(gap));

  return (
    <section className="flex flex-col gap-4">
      <p className="text-sm text-muted-foreground">
        Across your {report.jobs} best-fitting jobs · {report.gaps.length} skills
        {Number(report.cost_usd) > 0 && ` · new skill names merged for $${report.cost_usd}`}
      </p>
      {report.gaps.length === 0 && <p>Nothing missing in any of them.</p>}
      <GapList gaps={common} total={report.jobs} />
      {once.length > 0 && (
        // Most skills come up in one ad only: kept, but out of the way
        <details className="rounded-lg border p-4 text-sm">
          <summary className="cursor-pointer font-medium">
            Asked for by one job only ({once.length})
          </summary>
          <div className="mt-3">
            <GapList gaps={once} total={report.jobs} />
          </div>
        </details>
      )}
    </section>
  );
}

function GapList({ gaps, total }: { gaps: SkillGap[]; total: number }) {
  return (
    <ol className="flex flex-col gap-3">
      {gaps.map((gap) => (
        <li key={gap.skill}>
          <GapRow gap={gap} total={total} />
        </li>
      ))}
    </ol>
  );
}

function GapRow({ gap, total }: { gap: SkillGap; total: number }) {
  const share = (n: number) => `${(n / total) * 100}%`;
  return (
    <details className="group rounded-lg border p-4 text-sm">
      <summary className="flex cursor-pointer list-none flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-base font-medium">{gap.skill}</span>
          {gap.must > 0 && <Badge variant="destructive">must-have in {gap.must}</Badge>}
          {gap.nice > 0 && <Badge variant="outline">nice to have in {gap.nice}</Badge>}
          {gap.unlocks > 0 && (
            <Badge>
              the only gap in {gap.unlocks} job{gap.unlocks > 1 ? "s" : ""}
            </Badge>
          )}
          <span className="ml-auto text-xs text-muted-foreground group-open:hidden">Show jobs</span>
          <span className="ml-auto hidden text-xs text-muted-foreground group-open:inline">
            Hide jobs
          </span>
        </div>
        {/* Share of the jobs that ask for it: must-haves, then nice-to-haves */}
        <div
          className="flex h-1.5 overflow-hidden rounded-full bg-muted"
          role="img"
          aria-label={`${gap.must + gap.nice} of ${total} jobs`}
        >
          <div className="bg-rose-500" style={{ width: share(gap.must) }} />
          <div className="bg-amber-400" style={{ width: share(gap.nice) }} />
        </div>
      </summary>
      <ul className="mt-4 flex flex-col gap-3">
        {gap.jobs.map((job) => (
          <li key={job.job_id}>
            <Link href={`/jobs/${job.job_id}`} className="font-medium hover:underline">
              {job.title}
            </Link>{" "}
            <span className="text-muted-foreground">
              · {job.company} · Fit {job.score} ·{" "}
              {job.importance === "must" ? "must-have" : "nice to have"}
            </span>
            <blockquote className="mt-1 border-l-2 pl-3 text-muted-foreground">
              <span className="text-xs font-medium uppercase">Ad: </span>
              {job.ad_quote}
            </blockquote>
          </li>
        ))}
      </ul>
    </details>
  );
}

function GapsSkeleton() {
  return (
    <div className="flex flex-col gap-3">
      {[0, 1, 2, 3].map((i) => (
        <Skeleton key={i} className="h-16 w-full" />
      ))}
    </div>
  );
}
