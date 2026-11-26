// The URLs of the interface, apart from React, so that every view can be shared as a link.

import { ApiError } from "./api.ts";
import type { Run, RunImage } from "./api.ts";

export const NEW_RUN_PATH = "/";
export const HISTORY_PATH = "/history";

export type View = "new" | "history";

export function runPath(runId: string): string {
  return `${HISTORY_PATH}/${encodeURIComponent(runId)}`;
}

export function imagePath(runId: string, imageId: string): string {
  return `${runPath(runId)}/${encodeURIComponent(imageId)}`;
}

/** The view a pathname belongs to: "History" covers every URL under /history. */
export function viewOf(pathname: string): View | null {
  if (pathname === NEW_RUN_PATH) {
    return "new";
  }
  if (pathname === HISTORY_PATH || pathname.startsWith(`${HISTORY_PATH}/`)) {
    return "history";
  }
  return null;
}

/** The backend refuses an unknown id with 404 and a malformed one with 400: both are not found. */
export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 404 || error.status === 400);
}

/** The image of a URL: `null` when the URL names none, `undefined` when the run has no such image. */
export function imageOf(run: Run, imageId: string | undefined): RunImage | null | undefined {
  if (imageId === undefined) {
    return null;
  }
  return run.images.find((image) => image.id === imageId);
}
