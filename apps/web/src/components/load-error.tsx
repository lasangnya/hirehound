"use client";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

/** For error.tsx files. In production the server's error message isn't sent
 * to the browser, so this stays generic. */
export function LoadError({ what, retry }: { what: string; retry: () => void }) {
  return (
    <main className="mx-auto w-full max-w-3xl px-4 py-10">
      <Alert variant="destructive">
        <AlertTitle>Couldn&apos;t load {what}</AlertTitle>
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
