"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import type { Run, RunImage } from "../lib/api.ts";
import { api } from "../lib/api.ts";
import { galleryFromRun } from "../lib/gallery.ts";
import { HISTORY_PATH, imageOf, imagePath, isNotFound, runPath } from "../lib/routes.ts";
import { Gallery } from "./Gallery.tsx";
import { ImageDetails } from "./ImageDetails.tsx";

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div className="space-y-2">
      <p role="alert" className="text-sm text-red-700">
        {messageOf(error)}
      </p>
      <button type="button" onClick={onRetry} className="rounded border px-3 py-1 text-sm">
        Try again
      </button>
    </div>
  );
}

const BACK_LINK = "inline-block rounded border px-3 py-1 text-sm";

export function NotFound({ message }: { message: string }) {
  return (
    <div data-testid="not-found" className="space-y-2">
      <p className="text-sm">{message}</p>
      <Link href={HISTORY_PATH} className={BACK_LINK}>
        Back to history
      </Link>
    </div>
  );
}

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

export function RunList({ runs }: { runs: Run[] }) {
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
          <Link
            href={runPath(run.id)}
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
          </Link>
        </li>
      ))}
    </ol>
  );
}

export function ReopenedRun({ run, onOpen }: { run: Run; onOpen: (image: RunImage) => void }) {
  return (
    <div data-testid="history-reopened" data-run-id={run.id} className="space-y-4">
      <Link href={HISTORY_PATH} className={BACK_LINK}>
        Back to history
      </Link>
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

/** The list of past runs, on /history. Mounted on each visit, so it includes the newest runs. */
export function History() {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);

  const load = useCallback(() => {
    api.listRuns().then(
      (found) => {
        setRuns(found);
        setLoadError(null);
      },
      (failure: unknown) => setLoadError(failure),
    );
  }, []);

  useEffect(load, [load]);

  if (loadError !== null) {
    return <LoadError error={loadError} onRetry={load} />;
  }
  if (runs === null) {
    return <p className="text-sm text-neutral-500">Loading past runs…</p>;
  }
  return <RunList runs={runs} />;
}

/** One run, on /history/[runId], with an image open in `ImageDetails` on /history/[runId]/[imageId]. */
export function RunView() {
  const { runId, imageId } = useParams<{ runId: string; imageId?: string }>();
  const router = useRouter();
  const [run, setRun] = useState<Run | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);

  const load = useCallback(() => {
    api.getRun(runId).then(
      (found) => {
        setRun(found);
        setLoadError(null);
      },
      (failure: unknown) => setLoadError(failure),
    );
  }, [runId]);

  useEffect(load, [load]);

  if (loadError !== null) {
    return isNotFound(loadError) ? (
      <NotFound message={`Run ${runId} was not found.`} />
    ) : (
      <LoadError error={loadError} onRetry={load} />
    );
  }
  if (run === null || run.id !== runId) {
    return <p className="text-sm text-neutral-500">Loading the run…</p>;
  }
  const image = imageOf(run, imageId);
  if (image === undefined) {
    return <NotFound message={`Image ${imageId} of run ${runId} was not found.`} />;
  }

  function close(closed: RunImage) {
    // Going back from the image also closes it, and then the URL has already changed.
    if (window.location.pathname === imagePath(closed.run_id, closed.id)) {
      router.push(runPath(closed.run_id), { scroll: false });
    }
  }

  return (
    <>
      <ReopenedRun
        run={run}
        onOpen={(opened) => router.push(imagePath(opened.run_id, opened.id), { scroll: false })}
      />
      {image && <ImageDetails key={image.id} image={image} onClose={() => close(image)} />}
    </>
  );
}
