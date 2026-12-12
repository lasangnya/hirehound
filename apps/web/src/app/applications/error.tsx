"use client"; // error boundaries are Client Components

import { LoadError } from "@/components/load-error";

export default function TrackerError({ retry }: { error: unknown; retry: () => void }) {
  return <LoadError what="your applications" retry={retry} />;
}
