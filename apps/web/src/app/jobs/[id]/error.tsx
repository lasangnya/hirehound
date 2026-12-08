"use client"; // error boundaries are Client Components

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

/** Shown when loading the job fails (API down, bad token). In production the
 * server's error message isn't sent to the browser, so this stays generic. */
export default function JobError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <main className="mx-auto w-full max-w-3xl px-4 py-10">
      <Alert variant="destructive">
        <AlertTitle>Couldn&apos;t load this job</AlertTitle>
        <AlertDescription className="flex flex-col items-start gap-3">
          <span>Is the Hirehound API running? The server log has the details.</span>
          <Button size="sm" variant="outline" onClick={retry}>
            Try again
          </Button>
        </AlertDescription>
      </Alert>
    </main>
  );
}
