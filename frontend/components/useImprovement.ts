"use client";

import { useEffect, useRef, useState } from "react";

import type { JobEvent, RunImage } from "../lib/api.ts";
import { api, messageOf } from "../lib/api.ts";
import { followJob } from "../lib/events.ts";
import type { ImprovementState } from "../lib/improvement.ts";
import {
  applyImprovementEvent,
  isImproving,
  newImprovement,
  sameImage,
} from "../lib/improvement.ts";

/** Runs one improvement at a time. It outlives the details view, which can close meanwhile. */
export function useImprovement() {
  const [improvement, setImprovement] = useState<ImprovementState | null>(null);
  const [improved, setImproved] = useState<RunImage[]>([]);
  const jobId = useRef<string | null>(null);
  const stopFollowing = useRef<(() => void) | null>(null);

  useEffect(() => () => stopFollowing.current?.(), []);

  function onEvent(event: JobEvent) {
    if (event.type === "image_ready") {
      setImproved((current) => [
        ...current.filter((other) => !sameImage(other, event.image)),
        event.image,
      ]);
    }
    setImprovement((current) => current && applyImprovementEvent(current, event));
  }

  async function improve(image: RunImage) {
    if (isImproving(improvement)) {
      return;
    }
    setImprovement(newImprovement(image));
    try {
      const job = await api.improveImage(image.run_id, image.id);
      jobId.current = job.job_id;
      setImprovement((current) => current && { ...current, phase: "running" });
      stopFollowing.current = followJob(job.job_id, {
        onEvent,
        onConnectionError: (retrying) => {
          if (!retrying) {
            onEvent({ type: "job_error", message: "The connection to the backend was lost." });
          }
        },
      });
    } catch (failure) {
      setImprovement(
        (current) => current && { ...current, phase: "failed", message: messageOf(failure) },
      );
    }
  }

  async function cancel() {
    if (jobId.current === null) {
      return;
    }
    // The last event may already have ended the job: do not go back from it.
    setImprovement(
      (current) =>
        current && (current.phase === "running" ? { ...current, phase: "cancelling", message: null } : current),
    );
    try {
      // The job ends with its `job_cancelled` event, or `job_done` if it was too late.
      await api.cancelJob(jobId.current);
    } catch (failure) {
      setImprovement(
        (current) =>
          current && {
            ...current,
            phase: current.phase === "cancelling" ? "running" : current.phase,
            message: messageOf(failure),
          },
      );
    }
  }

  /** Forget how a finished job ended. A job still running is kept. */
  function dismiss() {
    setImprovement((current) => (isImproving(current) ? current : null));
  }

  return { improvement, improved, improve, cancel, dismiss };
}
