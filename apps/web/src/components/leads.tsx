import { apiFetch } from "@/lib/server/api";
import { formatDay } from "@/lib/tracker";
import type { Lead } from "@/lib/types";

const MODE: Record<Lead["remote"], string | null> = {
  remote: "Remote",
  hybrid: "Hybrid",
  on_site: "On site",
  unknown: null,
};

/**
 * Jobs from LinkedIn alert emails, not clipped yet. An alert has no ad text
 * (and Hirehound never fetches LinkedIn pages), so these can't be scored:
 * open one on LinkedIn, clip it with the extension, and it joins the matches.
 * A Server Component: no JavaScript. Shows nothing when there are no leads,
 * and never breaks the page around it (the matches matter more).
 */
export async function Leads() {
  let leads: Lead[];
  try {
    const response = await apiFetch("/leads");
    if (!response.ok) return null;
    leads = (await response.json()) as Lead[];
  } catch {
    return null;
  }
  if (leads.length === 0) return null;

  return (
    <section aria-labelledby="leads" className="flex flex-col gap-3">
      <div>
        <h2 id="leads" className="text-lg font-medium">
          From your LinkedIn alerts{" "}
          <span className="text-sm font-normal text-muted-foreground">{leads.length}</span>
        </h2>
        <p className="text-sm text-muted-foreground">
          Alerts don&apos;t include the ad. Open one on LinkedIn and clip it to see its fit.
        </p>
      </div>
      <ul className="flex flex-col divide-y rounded-lg border text-sm">
        {leads.map((lead) => {
          const facts = [
            lead.company,
            lead.location,
            MODE[lead.remote],
            lead.received_at && `alert ${formatDay(lead.received_at.slice(0, 10))}`,
            ...lead.notes,
          ].filter(Boolean);
          return (
            <li key={lead.job_id} className="flex flex-col gap-0.5 px-4 py-3">
              <a
                href={lead.url}
                target="_blank"
                rel="noopener noreferrer"
                className="w-fit font-medium hover:underline"
              >
                {lead.title} <span aria-hidden>↗</span>
                <span className="sr-only">(opens LinkedIn)</span>
              </a>
              <span className="text-muted-foreground">{facts.join(" · ")}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
