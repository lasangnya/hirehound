import Link from "next/link";
import { Suspense } from "react";

import { CurrentNavLinks, NavLinks } from "@/components/nav-links";

/**
 * The top bar. The links mark the open page, which needs the URL: on a page
 * like /jobs/[id] that's only known per request, so they sit in <Suspense>.
 * The static shell shows them unmarked; the mark comes with the request.
 */
export function SiteNav() {
  return (
    <nav className="border-b">
      <div className="mx-auto flex w-full max-w-6xl items-center gap-6 px-4 py-3 text-sm">
        <Link href="/" className="font-semibold">
          Hirehound
        </Link>
        <Suspense fallback={<NavLinks current={null} />}>
          <CurrentNavLinks />
        </Suspense>
      </div>
    </nav>
  );
}
