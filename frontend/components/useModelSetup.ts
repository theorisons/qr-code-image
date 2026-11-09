"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { followSetup } from "../lib/events.ts";
import { applySetupEvent, CONNECTION_LOST, newSetup } from "../lib/setup.ts";

/** Follows the model download as soon as models are `missing`. */
export function useModelSetup(missing: boolean) {
  const [setup, setSetup] = useState(newSetup);
  const stopFollowing = useRef<(() => void) | null>(null);

  const follow = useCallback(() => {
    const stop = followSetup({
      onEvent: (event) => setSetup((current) => applySetupEvent(current, event)),
      onConnectionError: () => {
        // A stalled bar would say nothing. A download still running is joined again on retry.
        stop();
        setSetup((current) =>
          applySetupEvent(current, { type: "job_error", message: CONNECTION_LOST }),
        );
      },
    });
    stopFollowing.current = stop;
  }, []);

  useEffect(() => {
    if (!missing) {
      return undefined;
    }
    follow();
    return () => stopFollowing.current?.();
  }, [missing, follow]);

  function retry() {
    setSetup(newSetup());
    follow();
  }

  return { setup, retry };
}
