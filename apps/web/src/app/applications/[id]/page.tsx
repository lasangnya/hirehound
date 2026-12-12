import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { ApplicationForm } from "@/components/application-form";
import { DocumentActions } from "@/components/document-actions";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { isJobId } from "@/lib/job-id";
import { apiFetch } from "@/lib/server/api";
import { documentFilename, formatDay, statusLabel } from "@/lib/tracker";
import type { ApplicationDetail } from "@/lib/types";

/**
 * /applications/{id}: what was approved for one job (cover letter and
 * tailored CV, ready to copy into the company's form) and where it stands.
 * The documents are read-only: they're what the user approved, and once
 * sent, what the company has. Shown as plain text, never as HTML.
 */
export default function ApplicationPage({ params }: PageProps<"/applications/[id]">) {
  return (
    <main className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-10">
      <Link href="/applications" className="text-sm text-muted-foreground hover:underline">
        ← Tracker
      </Link>
      <Suspense fallback={<ApplicationSkeleton />}>
        {params.then(({ id }) => (
          <Application id={id} />
        ))}
      </Suspense>
    </main>
  );
}

async function loadApplication(id: string): Promise<ApplicationDetail> {
  if (!isJobId(id)) notFound(); // application ids are UUIDs too
  const response = await apiFetch(`/applications/${id}`);
  if (response.status === 404) notFound();
  if (!response.ok) throw new Error(`the API answered ${response.status}`);
  return (await response.json()) as ApplicationDetail;
}

async function Application({ id }: { id: string }) {
  const application = await loadApplication(id);
  const today = new Date().toISOString().slice(0, 10); // the date field's max
  const facts = [
    application.company,
    application.location,
    application.applied_on
      ? `applied ${formatDay(application.applied_on)}`
      : `saved ${formatDay(application.created_at.slice(0, 10))}`,
  ].filter(Boolean); // a clipped ad may have no location

  return (
    <>
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold">{application.title}</h1>
          <Badge variant="secondary">{statusLabel(application.status)}</Badge>
          {application.score !== null && <Badge variant="outline">Fit {application.score}</Badge>}
        </div>
        <p className="text-muted-foreground">{facts.join(" · ")}</p>
        <div className="flex flex-wrap gap-4 text-sm">
          <a
            href={application.url}
            target="_blank"
            rel="noopener noreferrer"
            className="underline underline-offset-4"
          >
            Original ad ↗
          </a>
          <Link href={`/jobs/${application.job_id}`} className="underline underline-offset-4">
            Fit and the agent&apos;s run
          </Link>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
        <div className="flex min-w-0 flex-col gap-6">
          <Document
            title="Cover letter"
            text={application.cover_letter}
            filename={documentFilename(application.company, "cover-letter")}
          />
          <Document
            title="Tailored CV"
            text={application.tailored_cv}
            filename={documentFilename(application.company, "cv")}
          />
        </div>
        <aside aria-label="Status" className="lg:sticky lg:top-6 lg:self-start">
          <div className="rounded-lg border p-4">
            <ApplicationForm application={application} today={today} />
          </div>
        </aside>
      </div>
    </>
  );
}

function Document({ title, text, filename }: { title: string; text: string; filename: string }) {
  return (
    <section className="flex flex-col gap-2" aria-label={title}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-medium">{title}</h2>
        <DocumentActions text={text} filename={filename} />
      </div>
      <pre className="rounded-lg border bg-muted/30 p-4 font-sans text-sm leading-relaxed whitespace-pre-wrap">
        {text}
      </pre>
    </section>
  );
}

function ApplicationSkeleton() {
  return (
    <div className="flex flex-col gap-4">
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-4 w-1/2" />
      <Skeleton className="h-96 w-full" />
    </div>
  );
}
