"use client"; // error boundaries are Client Components

import { LoadError } from "@/components/load-error";

export default function ApplicationError({ retry }: { error: unknown; retry: () => void }) {
  return <LoadError what="this application" retry={retry} />;
}
