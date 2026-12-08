import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { JobDetailView } from "@/components/job-detail-view";
import { Skeleton } from "@/components/ui/skeleton";
import { isJobId } from "@/lib/job-id";
import { apiFetch } from "@/lib/server/api";
import type { JobDetail } from "@/lib/types";

/**
 * /jobs/{id}: one job ad with its fit verdict.
 *
 * `params` is a Promise: the id is only known per request. With Cache
 * Components, everything outside <Suspense> (the back link, the skeleton) is
 * prerendered once as a static shell and shown at once; the part inside
 * waits for the id and the API, then streams into the page.
 */
export default function JobPage({ params }: PageProps<"/jobs/[id]">) {
  return (
    <main className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-10">
      <Link href="/" className="text-sm text-muted-foreground hover:underline">
        ← All matches
      </Link>
      <Suspense fallback={<JobSkeleton />}>
        {params.then(({ id }) => (
          <Job id={id} />
        ))}
      </Suspense>
    </main>
  );
}

async function loadJob(id: string): Promise<JobDetail> {
  if (!isJobId(id)) notFound();
  const response = await apiFetch(`/jobs/${id}`);
  if (response.status === 404) notFound();
  if (!response.ok) throw new Error(`the API answered ${response.status}`);
  return (await response.json()) as JobDetail;
}

async function Job({ id }: { id: string }) {
  const job = await loadJob(id);
  return (
    <>
      <JobHeader job={job} />
      <JobDetailView job={job} />
    </>
  );
}

const REMOTE: Record<JobDetail["remote"], string | null> = {
  remote: "Remote",
  hybrid: "Hybrid",
  on_site: "On site",
  unknown: null,
};

function salary(job: JobDetail): string | null {
  if (job.salary_min === null && job.salary_max === null) return null;
  const amount = new Intl.NumberFormat("en", { maximumFractionDigits: 0 });
  const range = [job.salary_min, job.salary_max]
    .filter((n): n is number => n !== null)
    .map((n) => amount.format(n))
    .join("–");
  return `${range} ${job.salary_currency ?? ""}`.trim();
}

function JobHeader({ job }: { job: JobDetail }) {
  const posted = job.posted_at
    ? new Intl.DateTimeFormat("en-GB", { dateStyle: "medium" }).format(new Date(job.posted_at))
    : null;
  const facts = [
    job.company,
    job.location,
    REMOTE[job.remote],
    salary(job),
    job.language?.toUpperCase(),
    posted && `posted ${posted}`,
  ].filter(Boolean);
  return (
    <header className="flex flex-col gap-1">
      <h1 className="text-2xl font-semibold">{job.title}</h1>
      <p className="text-muted-foreground">{facts.join(" · ")}</p>
      <a
        href={job.url}
        target="_blank"
        rel="noopener noreferrer"
        className="w-fit text-sm underline underline-offset-4"
      >
        Original ad ↗
      </a>
    </header>
  );
}

function JobSkeleton() {
  return (
    <div className="flex flex-col gap-4">
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-4 w-1/2" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}
