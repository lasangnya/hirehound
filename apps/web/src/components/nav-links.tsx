"use client"; // usePathname: which page is open

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

const LINKS = [
  { href: "/", label: "Matches" },
  { href: "/gaps", label: "Skill gaps" },
  { href: "/applications", label: "Tracker" },
] as const;

function section(path: string): string {
  const other = LINKS.find((link) => link.href !== "/" && path.startsWith(link.href));
  return other?.href ?? "/"; // a job page belongs to Matches
}

export function CurrentNavLinks() {
  return <NavLinks current={section(usePathname())} />;
}

export function NavLinks({ current }: { current: string | null }) {
  return LINKS.map((link) => (
    <Link
      key={link.href}
      href={link.href}
      aria-current={current === link.href ? "page" : undefined}
      className={cn(
        "text-muted-foreground hover:text-foreground",
        current === link.href && "font-medium text-foreground",
      )}
    >
      {link.label}
    </Link>
  ));
}
