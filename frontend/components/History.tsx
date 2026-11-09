"use client";

import { useCallback, useEffect, useState } from "react";

import type { Run, RunImage } from "../lib/api.ts";
import { api } from "../lib/api.ts";
import { galleryFromRun } from "../lib/gallery.ts";
import { Gallery } from "./Gallery.tsx";

/** `created_at` is the local time of this Mac, written as ISO: read it as it is. */
function runDate(run: Run): string {
  return run.created_at.slice(0, 16).replace("T", " ");
}

function imagesKept(run: Run): string {
  const noun = run.count === 1 ? "image" : "images";
  return run.images.length === run.count
    ? `${run.count} ${noun}`
    : `${run.images.length} of ${run.count} ${noun}`;
}

export function RunList({ runs, onReopen }: { runs: Run[]; onReopen: (run: Run) => void }) {
  if (runs.length === 0) {
    return (
      <p data-testid="history-empty" className="text-sm text-neutral-600">
        No past runs yet. Generate some images and they will appear here.
      </p>
    );
  }

  return (
    <ol aria-label="Past runs, newest first" className="space-y-2">
      {runs.map((run) => (
        <li key={run.id} data-testid="history-run" data-run-id={run.id}>
          <button
            type="button"
            onClick={() => onReopen(run)}
            className="flex w-full cursor-pointer items-center gap-4 rounded border border-neutral-200 p-2 text-left hover:bg-neutral-100"
          >
            {/* The backend serves the file itself: next/image would only re-encode it. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={api.imageUrl(run.images[0])}
              alt=""
              loading="lazy"
              className="size-16 shrink-0 rounded object-cover"
            />
            <span className="min-w-0 flex-1 text-sm">
              <span className="block truncate font-medium">{run.prompt}</span>
              <span className="block truncate text-neutral-600">{run.content}</span>
              <span className="block text-neutral-600">
                {runDate(run)}, {imagesKept(run)}, best score {run.images[0].score}
              </span>
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}

export function ReopenedRun({
  run,
  onOpen,
  onBack,
}: {
  run: Run;
  onOpen: (image: RunImage) => void;
  onBack: () => void;
}) {
  return (
    <div data-testid="history-reopened" data-run-id={run.id} className="space-y-4">
      <button type="button" onClick={onBack} className="rounded border px-3 py-1 text-sm">
        Back to history
      </button>
      <div className="text-sm">
        <p className="font-medium break-words">{run.prompt}</p>
        <p className="break-all text-neutral-600">{run.content}</p>
        <p className="text-neutral-600">
          {runDate(run)}, {imagesKept(run)}
        </p>
      </div>
      <Gallery gallery={galleryFromRun(run)} onOpen={onOpen} />
    </div>
  );
}

export function History({ onOpen }: { onOpen: (image: RunImage) => void }) {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reopened, setReopened] = useState<Run | null>(null);

  const load = useCallback(() => {
    api.listRuns().then(
      (found) => {
        setRuns(found);
        setLoadError(null);
      },
      (failure: unknown) => setLoadError(failure instanceof Error ? failure.message : String(failure)),
    );
  }, []);

  useEffect(load, [load]);

  if (reopened !== null) {
    return <ReopenedRun run={reopened} onOpen={onOpen} onBack={() => setReopened(null)} />;
  }
  if (loadError !== null) {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm text-red-700">
          {loadError}
        </p>
        <button type="button" onClick={load} className="rounded border px-3 py-1 text-sm">
          Try again
        </button>
      </div>
    );
  }
  if (runs === null) {
    return <p className="text-sm text-neutral-500">Loading past runs…</p>;
  }
  return <RunList runs={runs} onReopen={setReopened} />;
}
