import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type { Job } from "@/lib/types";

/** One job: fit score, summary, and each claim with its quotes. Ad text is
 * untrusted, but React escapes every string it renders, so it can't inject HTML. */
export function JobCard({ job, failed }: { job: Job; failed?: string }) {
  const places = [job.location, ...job.other_locations].filter(Boolean).join(" · ");
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <Link href={`/jobs/${job.job_id}`} className="hover:underline">
            {job.title}
          </Link>
        </CardTitle>
        <CardDescription>
          {job.company}
          {places && ` · ${places}`}
          {job.language && ` · ${job.language.toUpperCase()}`}
          {" · "}
          <a href={job.url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-4">
            Original ad ↗
          </a>
        </CardDescription>
        <CardAction>
          <FitBadge job={job} failed={failed} />
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4 text-sm">
        {job.verdict ? <VerdictDetails job={job} /> : <Pending job={job} failed={failed} />}
      </CardContent>
    </Card>
  );
}

function FitBadge({ job, failed }: { job: Job; failed?: string }) {
  if (job.verdict) {
    const score = job.verdict.score;
    const variant = score >= 60 ? "default" : score >= 30 ? "secondary" : "outline";
    return <Badge variant={variant}>Fit {score}</Badge>;
  }
  if (failed) return <Badge variant="destructive">No verdict</Badge>;
  return <Badge variant="outline">Checking…</Badge>;
}

function VerdictDetails({ job }: { job: Job }) {
  const verdict = job.verdict!;
  return (
    <>
      <p>{verdict.summary}</p>
      {verdict.matched.length > 0 && (
        <div>
          <h3 className="mb-1 font-medium">You match</h3>
          <ul className="flex flex-col gap-2">
            {verdict.matched.map((item) => (
              <li key={item.requirement}>
                <span>✓ {item.requirement}</span>
                <Quote label="Ad" text={item.ad_quote} />
                <Quote label="Your CV" text={item.cv_quote} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {verdict.missing.length > 0 && (
        <div>
          <h3 className="mb-1 font-medium">Missing</h3>
          <ul className="flex flex-col gap-2">
            {verdict.missing.map((item) => (
              <li key={item.requirement}>
                <span>
                  ✗ {item.requirement}{" "}
                  <Badge variant={item.importance === "must" ? "destructive" : "outline"}>
                    {item.importance === "must" ? "must-have" : "nice-to-have"}
                  </Badge>
                </span>
                <Quote label="Ad" text={item.ad_quote} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {verdict.dropped.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {verdict.dropped.length} claim(s) left out: their quote wasn&apos;t found in the ad or your CV.
        </p>
      )}
    </>
  );
}

function Pending({ job, failed }: { job: Job; failed?: string }) {
  return (
    <>
      {failed ? (
        <p className="text-muted-foreground">The fit check failed for this job; try again later.</p>
      ) : (
        <Skeleton className="h-4 w-2/3" />
      )}
      {job.evidence.slice(0, 2).map((item) => (
        <Quote key={item.content} label={`Found (${item.method})`} text={item.content} />
      ))}
    </>
  );
}

function Quote({ label, text }: { label: string; text: string }) {
  return (
    <blockquote className="mt-1 border-l-2 pl-3 text-muted-foreground">
      <span className="text-xs font-medium uppercase">{label}: </span>
      {text.length > 240 ? `${text.slice(0, 240)}…` : text}
    </blockquote>
  );
}
