"use client"; // form state, the pending state of the save

import { startTransition, useActionState, useId, useState } from "react";

import { saveApplication, type SaveState } from "@/app/applications/actions";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { NOTES_MAX, STATUSES } from "@/lib/tracker";
import type { Application, ApplicationStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const NOTHING_YET: SaveState = { error: null, savedAt: null };

const FIELD =
  "h-9 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none " +
  "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 " +
  "disabled:cursor-not-allowed disabled:opacity-50 dark:bg-input/30";

/**
 * Status, applied date and notes of one application, saved with a Server
 * Action. Submitted from onSubmit, not <form action>: with `action`, React
 * resets the form once the action has run, and the menu jumped back to the
 * old status (found in the browser). The fields are controlled, and take the
 * saved values when the page re-renders with them (a new updated_at), so the
 * form shows what was stored: today's date if left empty, trimmed notes.
 */
export function ApplicationForm({ application, today }: { application: Application; today: string }) {
  const [state, action, pending] = useActionState(
    saveApplication.bind(null, application.id),
    NOTHING_YET,
  );
  const [status, setStatus] = useState<ApplicationStatus>(application.status);
  const [appliedOn, setAppliedOn] = useState(application.applied_on ?? "");
  const [notes, setNotes] = useState(application.notes ?? "");
  // Adjusting state to new props during render, React's pattern for this
  const [shown, setShown] = useState(application.updated_at);
  if (shown !== application.updated_at) {
    setShown(application.updated_at);
    setStatus(application.status);
    setAppliedOn(application.applied_on ?? "");
    setNotes(application.notes ?? "");
  }
  const ids = { status: useId(), date: useId(), dateHint: useId(), notes: useId() };
  const ready = status === "ready";

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        startTransition(() => action(form));
      }}
      className="flex flex-col gap-4"
    >
      <div className="flex flex-col gap-1.5">
        <label htmlFor={ids.status} className="text-sm font-medium">
          Status
        </label>
        <select
          id={ids.status}
          name="status"
          value={status}
          onChange={(e) => setStatus(e.target.value as ApplicationStatus)}
          className={FIELD}
        >
          {STATUSES.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor={ids.date} className="text-sm font-medium">
          Applied on
        </label>
        <input
          id={ids.date}
          name="applied_on"
          type="date"
          max={today}
          value={ready ? "" : appliedOn}
          onChange={(e) => setAppliedOn(e.target.value)}
          disabled={ready}
          aria-describedby={ids.dateHint}
          className={FIELD}
        />
        <p id={ids.dateHint} className="text-xs text-muted-foreground">
          {ready ? "Not sent yet." : "Today if left empty."}
        </p>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor={ids.notes} className="text-sm font-medium">
          Notes
        </label>
        <Textarea
          id={ids.notes}
          name="notes"
          value={notes}
          maxLength={NOTES_MAX}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="Contact, next step, how it went…"
          rows={4}
        />
      </div>

      <div className="flex items-center gap-3">
        <Button type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save"}
        </Button>
        <p aria-live="polite" className="text-sm text-muted-foreground">
          {!pending && !state.error && state.savedAt !== null && "Saved."}
        </p>
      </div>
      {state.error && (
        <p role="alert" className="text-sm text-destructive">
          {state.error}
        </p>
      )}
    </form>
  );
}

/**
 * The status alone, as a menu that saves when changed: for the tracker list.
 * Needs JavaScript, like the detail page's form.
 *
 * Uncontrolled on purpose: React resets the form once the action has run, so
 * the menu goes back to `defaultValue`. After a save that's the new status
 * (refresh() has re-rendered the page); after a failed save, the old one.
 */
export function StatusMenu({ application }: { application: Application }) {
  const [state, action, pending] = useActionState(
    saveApplication.bind(null, application.id),
    NOTHING_YET,
  );

  return (
    <form action={action} className="flex flex-col items-end gap-1">
      <select
        name="status"
        defaultValue={application.status}
        aria-label={`Status of ${application.title} at ${application.company}`}
        aria-busy={pending}
        disabled={pending}
        onChange={(e) => e.currentTarget.form?.requestSubmit()}
        className={cn(FIELD, "h-8 w-auto text-xs", pending && "opacity-60")}
      >
        {STATUSES.map((s) => (
          <option key={s.value} value={s.value}>
            {s.label}
          </option>
        ))}
      </select>
      {state.error && (
        <p role="alert" className="max-w-48 text-right text-xs text-destructive">
          {state.error}
        </p>
      )}
    </form>
  );
}
