// The state of the first-run model download, apart from React.

import type { SetupEvent } from "./api.ts";

export const CONNECTION_LOST = "The connection to the backend was lost.";

export interface SetupState {
  phase: "downloading" | "done" | "failed";
  downloadedBytes: number;
  /** Zero until the backend has said how much there is to fetch. */
  totalBytes: number;
  message: string | null;
}

export function newSetup(): SetupState {
  return { phase: "downloading", downloadedBytes: 0, totalBytes: 0, message: null };
}

export function applySetupEvent(state: SetupState, event: SetupEvent): SetupState {
  switch (event.type) {
    case "download_progress":
      return {
        ...state,
        downloadedBytes: event.downloaded_bytes,
        totalBytes: event.total_bytes,
      };
    case "job_done":
      return { ...state, phase: "done", message: null };
    case "job_error":
      return { ...state, phase: "failed", message: event.message };
  }
}

/** From 0 to 1, or `undefined` while the size is unknown, which draws a moving bar. */
export function setupFraction({ downloadedBytes, totalBytes }: SetupState): number | undefined {
  return totalBytes > 0 ? Math.min(downloadedBytes / totalBytes, 1) : undefined;
}

function formatBytes(bytes: number): string {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;
}

export function setupText(state: SetupState): string {
  const fraction = setupFraction(state);
  if (fraction === undefined) {
    return "Preparing the download…";
  }
  // Rounded down, so that 100% only ever means that everything has arrived.
  const percent = Math.floor(fraction * 100);
  return `Downloading the models: ${formatBytes(state.downloadedBytes)} of ${formatBytes(state.totalBytes)} (${percent}%)`;
}
