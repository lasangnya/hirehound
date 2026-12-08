import type { FilteredJob } from "@/lib/types";

/** Jobs the hard filters hid, with the reason and the ad's own words, so a
 * wrong filter is easy to spot. Collapsed by default (a native <details>). */
export function HiddenJobs({ jobs }: { jobs: FilteredJob[] }) {
  return (
    <details className="rounded-lg border p-4 text-sm">
      <summary className="cursor-pointer font-medium">Hidden by your filters ({jobs.length})</summary>
      <ul className="mt-3 flex flex-col gap-3">
        {jobs.map((job) => (
          <li key={job.job_id}>
            <span className="font-medium">{job.title}</span> · {job.company}
            {job.reasons.map((reason) => (
              <p key={reason.rule} className="text-muted-foreground">
                {reason.detail}
                {reason.quote && <> · “{reason.quote}”</>}
              </p>
            ))}
          </li>
        ))}
      </ul>
    </details>
  );
}
