"use client"; // error boundaries are Client Components

import { LoadError } from "@/components/load-error";

export default function JobError({ retry }: { error: unknown; retry: () => void }) {
  return <LoadError what="this job" retry={retry} />;
}
