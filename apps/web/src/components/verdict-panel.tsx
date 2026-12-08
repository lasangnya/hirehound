import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { itemKey } from "@/lib/highlight";
import type { VerdictState } from "@/lib/job-verdict";

interface Props {
  state: VerdictState;
  onRetry: () => void;
  onPoint: (key: string | null) => void; // hover: outline the quote in the ad
  onShow: (key: string) => void; // click: scroll to the quote
}

/** The fit verdict: score, summary, and every claim with its quotes. Each
 * claim found in the ad links to its marked quote there. */
export function VerdictPanel({ state, onRetry, onPoint, onShow }: Props) {
  if (state.status === "error") {
    return (
      <Alert variant="destructive">
        <AlertTitle>Couldn&apos;t check the fit</AlertTitle>
        <AlertDescription className="flex flex-col items-start gap-3">
          <span>{state.error}</span>
          <Button size="sm" variant="outline" onClick={onRetry}>
            Try again
          </Button>
        </AlertDescription>
      </Alert>
    );
  }

  const verdict = state.verdict;
  if (!verdict) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Fit</CardTitle>
          <CardDescription aria-live="polite">
            {state.message ?? "Loading the verdict…"}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-4 w-2/3" />
        </CardContent>
      </Card>
    );
  }

  const found = new Set(state.highlights.map((h) => itemKey(h.kind, h.index)));
  const variant = verdict.score >= 60 ? "default" : verdict.score >= 30 ? "secondary" : "outline";

  return (
    <Card>
      <CardHeader>
        <CardTitle>Fit</CardTitle>
        <CardDescription>
          {verdict.model}
          {verdict.cached ? " · cached" : state.cost ? ` · $${state.cost}` : ""}
        </CardDescription>
        <CardAction>
          <Badge variant={variant}>Fit {verdict.score}</Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4 text-sm">
        <p>{verdict.summary}</p>

        {verdict.matched.length > 0 && (
          <section>
            <h3 className="mb-1 font-medium">You match</h3>
            <ul className="flex flex-col gap-1">
              {verdict.matched.map((item, index) => (
                <Claim
                  key={index}
                  itemKey={itemKey("matched", index)}
                  inAd={found.has(itemKey("matched", index))}
                  onPoint={onPoint}
                  onShow={onShow}
                >
                  <span>✓ {item.requirement}</span>
                  <span className="block text-muted-foreground">
                    <span className="text-xs font-medium uppercase">Your CV: </span>
                    {item.cv_quote}
                  </span>
                </Claim>
              ))}
            </ul>
          </section>
        )}

        {verdict.missing.length > 0 && (
          <section>
            <h3 className="mb-1 font-medium">Missing</h3>
            <ul className="flex flex-col gap-1">
              {verdict.missing.map((item, index) => (
                <Claim
                  key={index}
                  itemKey={itemKey("missing", index)}
                  inAd={found.has(itemKey("missing", index))}
                  onPoint={onPoint}
                  onShow={onShow}
                >
                  <span>
                    ✗ {item.requirement}{" "}
                    <Badge variant={item.importance === "must" ? "destructive" : "outline"}>
                      {item.importance === "must" ? "must-have" : "nice-to-have"}
                    </Badge>
                  </span>
                </Claim>
              ))}
            </ul>
          </section>
        )}

        {verdict.dropped.length > 0 && (
          <p className="text-xs text-muted-foreground">
            {verdict.dropped.length} claim(s) left out: their quote wasn&apos;t found in the ad or
            your CV.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function Claim({
  itemKey: key,
  inAd,
  onPoint,
  onShow,
  children,
}: {
  itemKey: string;
  inAd: boolean;
  onPoint: (key: string | null) => void;
  onShow: (key: string) => void;
  children: React.ReactNode;
}) {
  if (!inAd) return <li className="px-2 py-1">{children}</li>;
  // A button, so the claim is reachable and usable from the keyboard too
  return (
    <li>
      <button
        type="button"
        className="w-full rounded-md px-2 py-1 text-left hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"
        onMouseEnter={() => onPoint(key)}
        onMouseLeave={() => onPoint(null)}
        onFocus={() => onPoint(key)}
        onBlur={() => onPoint(null)}
        onClick={() => onShow(key)}
        title="Show in the ad"
      >
        {children}
      </button>
    </li>
  );
}
