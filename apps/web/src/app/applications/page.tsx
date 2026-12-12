import Link from "next/link";
import { Suspense } from "react";

import { StatusMenu } from "@/components/application-form";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/server/api";
import { formatDay, GROUPS, groupApplications } from "@/lib/tracker";
import type { Application } from "@/lib/types";

const HINTS: Record<(typeof GROUPS)[number]["id"], string> = {
  "to-send": "Drafts approved. Send them from the ad, then mark them applied.",
  "in-progress": "Sent, waiting for an answer or moving through interviews.",
  closed: "Rejected or withdrawn.",
};

/**
 * /applications: the tracker. Server-rendered; each row's status menu is a
 * small Client Component that saves with a Server Action (./actions.ts),
 * after which the page re-renders on the server and the row moves section.
 */
export default function TrackerPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-10">
      <header>
        <h1 className="text-2xl font-semibold">Tracker</h1>
        <p className="text-muted-foreground">Every application, from approved drafts to answer.</p>
      </header>
      <Suspense fallback={<TrackerSkeleton />}>
        <Tracker />
      </Suspense>
    </main>
  );
}

async function Tracker() {
  const response = await apiFetch("/applications");
  if (!response.ok) throw new Error(`the API answered ${response.status}`);
  const rows = (await response.json()) as Application[];

  if (rows.length === 0) {
    return (
      <p className="text-muted-foreground">
        Nothing here yet. Open one of your{" "}
        <Link href="/" className="underline underline-offset-4">
          matches
        </Link>{" "}
        and draft an application: once you approve the drafts, it shows up here.
      </p>
    );
  }

  const groups = groupApplications(rows);
  return GROUPS.filter((group) => groups[group.id].length > 0).map((group) => (
    <section key={group.id} aria-labelledby={group.id} className="flex flex-col gap-3">
      <div>
        <h2 id={group.id} className="text-lg font-medium">
          {group.title}{" "}
          <span className="text-sm font-normal text-muted-foreground">
            {groups[group.id].length}
          </span>
        </h2>
        <p className="text-sm text-muted-foreground">{HINTS[group.id]}</p>
      </div>
      <ul className="flex flex-col gap-3">
        {groups[group.id].map((application) => (
          <li key={application.id}>
            <Row application={application} />
          </li>
        ))}
      </ul>
    </section>
  ));
}

function Row({ application }: { application: Application }) {
  const when = application.applied_on
    ? `Applied ${formatDay(application.applied_on)}`
    : `Saved ${formatDay(application.created_at.slice(0, 10))}`;
  return (
    <div className="flex items-start gap-4 rounded-lg border p-4 text-sm">
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href={`/applications/${application.id}`}
            className="text-base font-medium hover:underline"
          >
            {application.title}
          </Link>
          {application.score !== null && <Badge variant="outline">Fit {application.score}</Badge>}
        </div>
        <p className="text-muted-foreground">
          {[application.company, application.location, when].filter(Boolean).join(" · ")}
        </p>
        {application.notes && <p className="truncate">{application.notes}</p>}
      </div>
      <StatusMenu application={application} />
    </div>
  );
}

function TrackerSkeleton() {
  return (
    <div className="flex flex-col gap-3">
      {[0, 1, 2].map((i) => (
        <Skeleton key={i} className="h-20 w-full" />
      ))}
    </div>
  );
}
