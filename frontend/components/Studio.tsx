"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { useCallback, useEffect, useRef, useState } from "react";

import type { JobEvent, JobRequest, SystemStatus } from "../lib/api.ts";
import { api } from "../lib/api.ts";
import { followJob } from "../lib/events.ts";
import type { GalleryState } from "../lib/gallery.ts";
import { applyJobEvent, newGallery } from "../lib/gallery.ts";
import type { View } from "../lib/routes.ts";
import { HISTORY_PATH, imagePath, NEW_RUN_PATH, viewOf } from "../lib/routes.ts";
import { Gallery } from "./Gallery.tsx";
import { ModelSetup } from "./ModelSetup.tsx";
import type { RunStatus } from "./RunForm.tsx";
import { RunForm } from "./RunForm.tsx";
import { useModelSetup } from "./useModelSetup.ts";

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/**
 * Rendered by the root layout, so the job, the gallery and the filled form live through every
 * navigation. `children` is the page of the URL: nothing on "/", a history view elsewhere.
 */
export function Studio({ children }: { children: ReactNode }) {
  const view = viewOf(usePathname());
  const router = useRouter();
  const [system, setSystem] = useState<SystemStatus | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [status, setStatus] = useState<RunStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const [gallery, setGallery] = useState<GalleryState | null>(null);
  const jobId = useRef<string | null>(null);
  const stopFollowing = useRef<(() => void) | null>(null);
  const modelsMissing = system !== null && !system.models_ready;
  const { setup, retry: retrySetup } = useModelSetup(modelsMissing);
  const settingUp = modelsMissing && setup.phase !== "done";

  const load = useCallback(() => {
    api.getSystem().then(
      (found) => {
        setSystem(found);
        setLoadError(null);
      },
      (failure: unknown) => setLoadError(messageOf(failure)),
    );
  }, []);

  useEffect(load, [load]);
  useEffect(() => () => stopFollowing.current?.(), []);

  function onJobEvent(event: JobEvent) {
    setGallery((current) => current && applyJobEvent(current, event));
    if (event.type === "job_error") {
      setError(event.message);
    }
    if (event.type === "job_done" || event.type === "job_cancelled" || event.type === "job_error") {
      setStatus("idle");
    }
  }

  async function generate(request: JobRequest) {
    setError(null);
    setStatus("starting");
    try {
      const job = await api.startJob(request);
      jobId.current = job.job_id;
      setGallery(newGallery());
      setStatus("running");
      stopFollowing.current = followJob(job.job_id, {
        onEvent: onJobEvent,
        onConnectionError: (retrying) => {
          if (!retrying) {
            onJobEvent({ type: "job_error", message: "The connection to the backend was lost." });
          }
        },
      });
    } catch (failure) {
      setError(messageOf(failure));
      setStatus("idle");
    }
  }

  async function cancel() {
    if (jobId.current === null) {
      return;
    }
    setStatus("cancelling");
    try {
      // The run ends with its `job_cancelled` event, or `job_done` if it was too late.
      await api.cancelJob(jobId.current);
    } catch (failure) {
      setError(messageOf(failure));
      // The last event may have arrived in the meantime: do not go back from idle.
      setStatus((current) => (current === "cancelling" ? "running" : current));
    }
  }

  function viewLink(target: View, href: string, label: string) {
    return (
      <Link
        href={href}
        aria-current={view === target ? "page" : undefined}
        className="rounded border px-3 py-1 text-sm aria-[current=page]:bg-neutral-900 aria-[current=page]:text-white"
      >
        {label}
      </Link>
    );
  }

  function newRun() {
    if (system === null) {
      return loadError === null ? (
        <p className="text-sm text-neutral-500">Loading settings…</p>
      ) : (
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
    return (
      <div className="max-w-xl space-y-4">
        {settingUp && <ModelSetup setup={setup} onRetry={retrySetup} />}
        <RunForm
          defaults={system.defaults}
          maxCount={system.max_count}
          status={status}
          locked={settingUp}
          machine={system}
          error={error}
          onGenerate={generate}
          onCancel={cancel}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <nav aria-label="Views" className="flex gap-2">
        {viewLink("new", NEW_RUN_PATH, "New run")}
        {viewLink("history", HISTORY_PATH, "History")}
      </nav>
      {/* Only hidden, so that the filled form is still there on return. */}
      <div hidden={view !== "new"} className="space-y-8">
        {newRun()}
        {/* An image opens on its own URL, which shows its run and can be shared. */}
        {view === "new" && gallery && (
          <Gallery
            gallery={gallery}
            onOpen={(image) => router.push(imagePath(image.run_id, image.id), { scroll: false })}
          />
        )}
      </div>
      {children}
    </div>
  );
}
