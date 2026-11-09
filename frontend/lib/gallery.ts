// State of the live gallery, apart from React: what the events of one job have shown so far.

import type { JobEvent, Run, RunImage } from "./api.ts";

export type GalleryPhase = "running" | "done" | "cancelled" | "failed";

export interface GalleryProgress {
  imageIndex: number;
  step: number;
  totalSteps: number;
}

export interface GalleryState {
  phase: GalleryPhase;
  /** Images asked for, `null` while the job waits in the queue. */
  total: number | null;
  /** Latest generation step, `null` before the first one. */
  progress: GalleryProgress | null;
  /** Always sorted by score, best first. */
  images: RunImage[];
}

export function newGallery(): GalleryState {
  return { phase: "running", total: null, progress: null, images: [] };
}

/** The order of `GET /api/runs/{run_id}`: score, best first, then id. */
export function compareImages(a: RunImage, b: RunImage): number {
  return b.score - a.score || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/** A gallery showing a past run. */
export function galleryFromRun(run: Run): GalleryState {
  return {
    phase: "done",
    total: run.images.length,
    progress: null,
    images: [...run.images].sort(compareImages),
  };
}

export function applyJobEvent(gallery: GalleryState, event: JobEvent): GalleryState {
  switch (event.type) {
    case "job_started":
      return { ...gallery, total: event.total };
    case "progress":
      return {
        ...gallery,
        progress: {
          imageIndex: event.image_index,
          step: event.step,
          totalSteps: event.total_steps,
        },
      };
    case "image_ready":
      return { ...gallery, images: [...gallery.images, event.image].sort(compareImages) };
    case "job_done":
      return { ...gallery, phase: "done" };
    case "job_cancelled":
      return { ...gallery, phase: "cancelled" };
    case "job_error":
      return { ...gallery, phase: "failed" };
  }
}

/** Share of the generation steps of the whole job already run, from 0 to 1. */
export function progressFraction({ total, progress }: GalleryState): number {
  if (total === null || progress === null) {
    return 0;
  }
  return (progress.imageIndex + progress.step / progress.totalSteps) / total;
}

function imageCount(count: number): string {
  return count === 1 ? "1 image" : `${count} images`;
}

export function progressText(gallery: GalleryState): string {
  const { phase, total, progress, images } = gallery;
  // Improved versions come on top of the images the job generated.
  const generated = images.filter((image) => !image.improved_from).length;
  switch (phase) {
    case "done":
      return `Done: ${imageCount(generated)}.`;
    case "cancelled":
      return generated > 0 ? `Cancelled: ${imageCount(generated)} kept.` : "Cancelled.";
    case "failed":
      return generated > 0 ? `Stopped: ${imageCount(generated)} kept.` : "Stopped.";
    case "running":
      if (total === null) {
        return "Waiting for the GPU…";
      }
      if (progress === null) {
        return "Starting…";
      }
      return `Image ${progress.imageIndex + 1} of ${total}, step ${progress.step} of ${progress.totalSteps}. ${generated} of ${total} ready.`;
  }
}
