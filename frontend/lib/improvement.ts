// State of an improvement job and of the versions of an image, apart from React.

import type { JobEvent, RunImage } from "./api.ts";
import { compareImages } from "./gallery.ts";

export type ImprovementPhase =
  | "starting"
  | "running"
  | "cancelling"
  | "done"
  | "cancelled"
  | "failed";

export interface ImprovementState {
  /** The original image being improved. */
  source: RunImage;
  phase: ImprovementPhase;
  /** False while the job waits in the queue. */
  started: boolean;
  /** Latest step, `null` before the first one. */
  progress: { step: number; totalSteps: number } | null;
  /** Why the job failed, or why a cancel was refused. */
  message: string | null;
}

export function newImprovement(source: RunImage): ImprovementState {
  return { source, phase: "starting", started: false, progress: null, message: null };
}

export function applyImprovementEvent(
  state: ImprovementState,
  event: JobEvent,
): ImprovementState {
  switch (event.type) {
    case "job_started":
      return { ...state, started: true };
    case "progress":
      return {
        ...state,
        started: true,
        progress: { step: event.step, totalSteps: event.total_steps },
      };
    case "image_ready":
      return state;
    case "job_done":
      return { ...state, phase: "done", message: null };
    case "job_cancelled":
      return { ...state, phase: "cancelled", message: null };
    case "job_error":
      return { ...state, phase: "failed", message: event.message };
  }
}

/** True until the job has ended, so while no other improvement can start. */
export function isImproving(state: ImprovementState | null): boolean {
  return state !== null && ["starting", "running", "cancelling"].includes(state.phase);
}

export function improvementFraction({ progress }: ImprovementState): number {
  return progress === null ? 0 : progress.step / progress.totalSteps;
}

export function improvementText(state: ImprovementState): string {
  switch (state.phase) {
    case "starting":
      return "Starting…";
    case "cancelling":
      return "Cancelling…";
    case "done":
      return "Improvement finished.";
    case "cancelled":
      return "Improvement cancelled. The original image is unchanged.";
    case "failed":
      return "Improvement failed. The original image is unchanged.";
    case "running":
      if (!state.started) {
        return "Waiting for the GPU…";
      }
      if (state.progress === null) {
        return "Starting…";
      }
      return `Step ${state.progress.step} of ${state.progress.totalSteps}.`;
  }
}

export function sameImage(a: RunImage, b: RunImage): boolean {
  return a.run_id === b.run_id && a.id === b.id;
}

/**
 * `images` with the versions from `improved` of the images it holds, replacing
 * an older copy, in the order of `GET /api/runs/{run_id}`.
 */
export function withImproved(images: RunImage[], improved: RunImage[]): RunImage[] {
  const added = improved.filter((version) =>
    images.some((image) => image.run_id === version.run_id && image.id === version.improved_from),
  );
  if (added.length === 0) {
    return images;
  }
  const kept = images.filter((image) => !added.some((version) => sameImage(version, image)));
  return [...kept, ...added].sort(compareImages);
}

export interface ImageVersions {
  original: RunImage | null;
  improved: RunImage | null;
}

/** The two versions of `image`, either of which is `null` when it is not among `images`. */
export function imageVersions(image: RunImage, images: RunImage[]): ImageVersions {
  if (image.improved_from) {
    const original = images.find(
      (other) => other.run_id === image.run_id && other.id === image.improved_from,
    );
    return { original: original ?? null, improved: image };
  }
  const improved = images.find(
    (other) => other.run_id === image.run_id && other.improved_from === image.id,
  );
  return { original: image, improved: improved ?? null };
}
