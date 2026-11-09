// Typed client for the local backend. The contract is in docs/architecture.md.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8765";

export type ReadStatus = "ok" | "wrong_content" | "not_found";

export interface Read {
  reader: string;
  status: ReadStatus;
  decoded: string | null;
}

export interface ConditionReport {
  name: string;
  label: string;
  passed: number;
  total: number;
  reads: Read[];
}

export interface ScoreReport {
  score: number;
  successful_reads: number;
  total_reads: number;
  expected: string;
  conditions: ConditionReport[];
}

export type ErrorCorrection = "L" | "M" | "Q" | "H";

export interface RunParameters {
  steps: number;
  guidance_scale: number;
  controlnet_scale: number;
  negative_prompt: string;
  ec: ErrorCorrection;
}

export interface ImprovementParameters {
  iterations: number;
  learning_rate: number;
  scanning_weight: number;
}

export interface ImageParameters extends RunParameters {
  improvement?: ImprovementParameters;
}

export interface RunImage {
  id: string;
  run_id: string;
  url: string;
  score: number;
  report: ScoreReport;
  seed: number;
  improved_from: string | null;
  parameters: ImageParameters;
  duration_seconds: number;
}

export interface Run {
  id: string;
  content: string;
  prompt: string;
  count: number;
  parameters: RunParameters;
  created_at: string;
  images: RunImage[];
}

export interface AdvancedOptions {
  steps?: number;
  guidance_scale?: number;
  controlnet_scale?: number;
  negative_prompt?: string;
  seed?: number | null;
  ec?: ErrorCorrection;
}

export interface JobRequest {
  content: string;
  prompt: string;
  count: number;
  advanced?: AdvancedOptions;
}

export interface StartedJob {
  job_id: string;
  run_id: string;
}

export type LastEvent =
  | { type: "job_done" }
  | { type: "job_cancelled" }
  | { type: "job_error"; message: string };

export type JobEvent =
  | { type: "job_started"; total: number }
  | { type: "progress"; image_index: number; step: number; total_steps: number }
  | { type: "image_ready"; image: RunImage }
  | LastEvent;

export type SetupEvent =
  | { type: "download_progress"; downloaded_bytes: number; total_bytes: number }
  | Exclude<LastEvent, { type: "job_cancelled" }>;

export interface RamPreset {
  name: string;
  min_ram_gib: number;
  precision: string;
  mps_memory_fraction: number;
}

export interface SystemStatus {
  ram_gib: number;
  preset: RamPreset | null;
  models_ready: boolean;
  seconds_per_image: number | null;
  defaults: RunParameters;
  max_count: number;
}

/** A refused request, or status 0 when the backend could not be reached. */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
  }
}

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

async function errorDetail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    const detail = (body as { detail?: unknown } | null)?.detail;
    if (typeof detail === "string") {
      return detail;
    }
  } catch {
    // Not JSON: fall through to the generic message.
  }
  return `The backend answered with status ${response.status}`;
}

export function createApiClient(baseUrl: string = API_URL) {
  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    let response: Response;
    try {
      response = await fetch(`${baseUrl}${path}`, { cache: "no-store", ...init });
    } catch {
      throw new ApiError(0, `The backend is not reachable at ${baseUrl}`);
    }
    if (!response.ok) {
      throw new ApiError(response.status, await errorDetail(response));
    }
    return (await response.json()) as T;
  }

  const id = encodeURIComponent;

  return {
    startJob: (body: JobRequest) =>
      request<StartedJob>("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    cancelJob: (jobId: string) =>
      request<{ cancelled: boolean }>(`/api/jobs/${id(jobId)}/cancel`, { method: "POST" }),
    listRuns: () => request<Run[]>("/api/runs"),
    getRun: (runId: string) => request<Run>(`/api/runs/${id(runId)}`),
    improveImage: (runId: string, imageId: string) =>
      request<{ job_id: string }>(`/api/runs/${id(runId)}/images/${id(imageId)}/improve`, {
        method: "POST",
      }),
    getSystem: () => request<SystemStatus>("/api/system"),
    imageUrl: (image: Pick<RunImage, "url">) => `${baseUrl}${image.url}`,
    downloadUrl: (image: Pick<RunImage, "url">) => `${baseUrl}${image.url}?download=1`,
    jobEventsUrl: (jobId: string) => `${baseUrl}/api/jobs/${id(jobId)}/events`,
    setupEventsUrl: () => `${baseUrl}/api/setup/events`,
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;

export const api = createApiClient();
