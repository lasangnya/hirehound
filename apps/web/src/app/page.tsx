import { Suspense } from "react";

import { JobFeed } from "@/components/job-feed";
import { Leads } from "@/components/leads";

/** A Server Component (the default in the App Router): rendered on the server,
 * sends no JavaScript of its own. The interactive part is <JobFeed />; the
 * leads from LinkedIn alerts stream in below it (they need the API). */
export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-10">
      <header>
        <h1 className="text-2xl font-semibold">Your matches</h1>
        <p className="text-muted-foreground">
          Fresh jobs ranked by how well they fit your CV, with quotes from the ad for every claim.
        </p>
      </header>
      <JobFeed />
      <Suspense fallback={null}>
        <Leads />
      </Suspense>
    </main>
  );
}
