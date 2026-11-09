"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { JobEvent, JobRequest, RunImage, SystemStatus } from "../lib/api.ts";
import { api, messageOf } from "../lib/api.ts";
import { followJob } from "../lib/events.ts";
import type { GalleryState } from "../lib/gallery.ts";
import { applyJobEvent, newGallery } from "../lib/gallery.ts";
import { imageVersions, withImproved } from "../lib/improvement.ts";
import { Gallery } from "./Gallery.tsx";
import { History } from "./History.tsx";
import { ImageDetails } from "./ImageDetails.tsx";
import { ModelSetup } from "./ModelSetup.tsx";
import type { RunStatus } from "./RunForm.tsx";
import { RunForm } from "./RunForm.tsx";
import { useImprovement } from "./useImprovement.ts";
import { useModelSetup } from "./useModelSetup.ts";

export function Studio() {
  const [system, setSystem] = useState<SystemStatus | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [status, setStatus] = useState<RunStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const [gallery, setGallery] = useState<GalleryState | null>(null);
  const [opened, setOpened] = useState<{ image: RunImage; images: RunImage[] } | null>(null);
  const [view, setView] = useState<"new" | "history">("new");
  const jobId = useRef<string | null>(null);
  const stopFollowing = useRef<(() => void) | null>(null);
  const { improvement, improved, improve, cancel: cancelImprovement, dismiss } = useImprovement();
  const modelsMissing = system !== null && !system.models_ready;
  const { setup, retry: retrySetup } = useModelSetup(modelsMissing);
  const settingUp = modelsMissing && setup.phase !== "done";
  const open = (image: RunImage, images: RunImage[]) => setOpened({ image, images });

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

  function viewButton(target: typeof view, label: string) {
    return (
      <button
        type="button"
        aria-current={view === target ? "page" : undefined}
        onClick={() => setView(target)}
        className="cursor-pointer rounded border px-3 py-1 text-sm aria-[current=page]:bg-neutral-900 aria-[current=page]:text-white"
      >
        {label}
      </button>
    );
  }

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
    <div className="space-y-6">
      <nav aria-label="Views" className="flex gap-2">
        {viewButton("new", "New run")}
        {viewButton("history", "History")}
      </nav>
      {/* Only hidden, so that a running job and the filled form are still there on return. */}
      <div hidden={view !== "new"} className="space-y-8">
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
        {gallery && (
          <Gallery
            gallery={{ ...gallery, images: withImproved(gallery.images, improved) }}
            onOpen={open}
          />
        )}
      </div>
      {/* Mounted on each visit, so the list includes the runs made since the last one. */}
      {view === "history" && <History onOpen={open} improved={improved} />}
      {opened && (
        <ImageDetails
          image={opened.image}
          versions={imageVersions(opened.image, withImproved(opened.images, improved))}
          improvement={improvement}
          onImprove={() => void improve(opened.image)}
          onCancelImprovement={() => void cancelImprovement()}
          onClose={() => {
            setOpened(null);
            dismiss();
          }}
        />
      )}
    </div>
  );
}
