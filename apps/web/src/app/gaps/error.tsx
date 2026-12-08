"use client"; // error boundaries are Client Components

import { LoadError } from "@/components/load-error";

export default function GapsError({ retry }: { error: unknown; retry: () => void }) {
  return <LoadError what="your skill gaps" retry={retry} />;
}
