import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-3 px-4 py-10">
      <h1 className="text-2xl font-semibold">Not found</h1>
      <p className="text-muted-foreground">This job isn&apos;t in Hirehound (any more).</p>
      <Link href="/" className="w-fit text-sm underline underline-offset-4">
        ← All matches
      </Link>
    </main>
  );
}
