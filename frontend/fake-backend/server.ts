// A stand-in for the real backend, for tests. It serves the routes and the event
// shapes of docs/architecture.md, keeps everything in memory, and never touches the GPU.
// backend/tests/test_fake_backend.py compares it with the real API.
//
// Routes under /__fake/ exist only here and let a test drive it:
//   POST /__fake/reset     clear everything and apply options (see FakeOptions)
//   POST /__fake/release   with hold on, let the running job go on: {"until": "<event type>"}
//                          stops after the next event of that type, {} releases all of it
//   POST /__fake/drop      cut every open event stream, as a network failure would
//   GET  /__fake/routes    the /api routes served, as [{method, path}]

import { randomBytes } from "node:crypto";
import { createServer } from "node:http";
import type { IncomingMessage, Server, ServerResponse } from "node:http";
import { fileURLToPath } from "node:url";
import { crc32, deflateSync } from "node:zlib";

import type {
  AdvancedOptions,
  ConditionReport,
  JobEvent,
  JobRequest,
  Read,
  Run,
  RunImage,
  RunParameters,
  ScoreReport,
  SetupEvent,
  SystemStatus,
} from "../lib/api.ts";

const HOST = "127.0.0.1";
const DEFAULT_PORT = 8766;
const FRONTEND_ORIGIN = "http://127.0.0.1:3765";

// The values of backend/qrimage/config.py and of scoring/.
const MAX_COUNT = 20;
const MAX_SEED = 2 ** 32 - 1;
const DEFAULTS = {
  steps: 30,
  guidance_scale: 7.5,
  controlnet_scale: 1.3,
  negative_prompt: "blurry, low quality, deformed",
};
const IMPROVEMENT = { iterations: 20, learning_rate: 0.1, scanning_weight: 500 };
const CONDITIONS = [
  ["full", "Full image"],
  ["half", "Half size"],
  ["small", "Small (200 px)"],
  ["blur", "Blur"],
  ["jpeg", "JPEG compression"],
  ["rotate", "Rotated"],
  ["perspective", "Perspective"],
  ["low_contrast", "Low contrast"],
];
const READERS = ["apple_vision", "zxing", "wechat"];
const TOTAL_READS = CONDITIONS.length * READERS.length;
// Most bytes each level holds within MAX_CANVAS (1024 px), which is QR version 6.
const CONTENT_BYTES = { L: 134, M: 106, Q: 74, H: 58 };
const CANVAS = 736;

const RUN_ID = /^\d{8}-\d{6}-[0-9a-f]{6}$/;
const IMAGE_ID = /^\d{3}(-improved)?$/;
const LAST_EVENTS = new Set(["job_done", "job_cancelled", "job_error"]);

export interface SeedRun {
  created_at: string;
  successfulReads: number[];
  content?: string;
  prompt?: string;
}

export interface FakeOptions {
  /** Keep jobs waiting until /__fake/release lets them go on. */
  hold: boolean;
  delayMs: number;
  /** Successful reads out of 24 for each new image, in turn. */
  successfulReads: number[];
  modelsReady: boolean;
  /** The next model download fails with this message, then a new one works. */
  setupError: string | null;
  /** A job stops with job_error after this many images. */
  failAfterImages: number | null;
  errorMessage: string;
  /** An improvement stops with job_error and this message, after one step. */
  improvementError: string | null;
  /** Past runs that exist from the start. */
  runs: SeedRun[];
}

const DEFAULT_OPTIONS: FakeOptions = {
  hold: false,
  delayMs: 5,
  successfulReads: [12, 20, 6, 24, 18, 3, 15, 22],
  modelsReady: true,
  setupError: null,
  failAfterImages: null,
  errorMessage: "The GPU ran out of memory",
  improvementError: null,
  runs: [],
};

type StreamEvent = JobEvent | SetupEvent;

interface PlannedEvent {
  event: StreamEvent;
  /** The side effect of this event, such as saving its image. */
  apply?: () => void;
  /** Set on the image_ready of this image, kept by a cancel once it is generated. */
  readyIndex?: number;
  /** Set on the last progress of this image: from then on, it is generated. */
  generatedIndex?: number;
}

interface FakeJob {
  id: string;
  run_id: string;
  plan: PlannedEvent[];
  events: StreamEvent[];
  streams: Set<ServerResponse>;
  allowance: number;
  started: boolean;
  finished: boolean;
  generated: Set<number>;
}

interface Context {
  params: Record<string, string>;
  query: URLSearchParams;
  request: IncomingMessage;
  response: ServerResponse;
}

interface Route {
  method: string;
  path: string;
  pattern: RegExp;
  names: string[];
  handle: (context: Context) => void | Promise<void>;
}

class HttpError extends Error {
  readonly status: number;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
  }
}

/** Python's round(), which sends halves to the even neighbour: 12.5 gives 12. */
function roundLikePython(value: number): number {
  const floor = Math.floor(value);
  const fraction = value - floor;
  if (fraction !== 0.5) {
    return Math.round(value);
  }
  return floor % 2 === 0 ? floor : floor + 1;
}

function buildReport(expected: string, wanted: number): ScoreReport {
  const successful = Math.max(0, Math.min(TOTAL_READS, wanted));
  let done = 0;
  const conditions = CONDITIONS.map(([name, label]): ConditionReport => {
    const reads = READERS.map((reader): Read => {
      done += 1;
      if (done <= successful) {
        return { reader, status: "ok", decoded: expected };
      }
      return done % 2 === 0
        ? { reader, status: "wrong_content", decoded: "https://other.example" }
        : { reader, status: "not_found", decoded: null };
    });
    const passed = reads.filter((read) => read.status === "ok").length;
    return { name, label, passed, total: reads.length, reads };
  });
  return {
    score: roundLikePython((100 * successful) / TOTAL_READS),
    successful_reads: successful,
    total_reads: TOTAL_READS,
    expected,
    conditions,
  };
}

function compareImages(a: RunImage, b: RunImage): number {
  return b.score - a.score || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

function pngChunk(type: string, data: Buffer): Buffer {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "latin1"), data]);
  const checksum = Buffer.alloc(4);
  checksum.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, checksum]);
}

/** A real PNG of a two-colour grid, its colour taken from the seed. */
function buildPng(seed: number): Buffer {
  const light = [(seed * 67) % 128 | 128, (seed * 131) % 128 | 128, (seed * 197) % 128 | 128];
  const dark = light.map((value) => value - 110);
  const raw = Buffer.alloc((1 + CANVAS * 3) * CANVAS);
  let offset = 0;
  for (let y = 0; y < CANVAS; y += 1) {
    offset += 1; // The PNG filter byte of the line, left at 0.
    for (let x = 0; x < CANVAS; x += 1) {
      const color = (Math.floor(x / 92) + Math.floor(y / 92)) % 2 === 0 ? light : dark;
      raw[offset] = color[0];
      raw[offset + 1] = color[1];
      raw[offset + 2] = color[2];
      offset += 3;
    }
  }
  const header = Buffer.alloc(13);
  header.writeUInt32BE(CANVAS, 0);
  header.writeUInt32BE(CANVAS, 4);
  header[8] = 8; // Bits per channel.
  header[9] = 2; // RGB.
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    pngChunk("IHDR", header),
    pngChunk("IDAT", deflateSync(raw)),
    pngChunk("IEND", Buffer.alloc(0)),
  ]);
}

function pad(value: number, width = 2): string {
  return String(value).padStart(width, "0");
}

function localTimestamp(now: Date): string {
  const date = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const time = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
  return `${date}T${time}.${pad(now.getMilliseconds(), 3)}000`;
}

function runIdFrom(createdAt: string): string {
  const digits = createdAt.replace(/\D/g, "");
  return `${digits.slice(0, 8)}-${digits.slice(8, 14)}-${randomBytes(3).toString("hex")}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value);
}

const ADVANCED_FIELDS: Record<string, (value: unknown) => boolean> = {
  steps: isInteger,
  guidance_scale: (value) => typeof value === "number",
  controlnet_scale: (value) => typeof value === "number",
  negative_prompt: (value) => typeof value === "string",
  seed: (value) => value === null || isInteger(value),
  ec: (value) => typeof value === "string",
};

/** Check the form of the body, as the backend's request model does: a failure is a 422. */
function parseJobRequest(body: unknown): JobRequest {
  if (!isRecord(body)) {
    throw new HttpError(422, "body: Input should be a valid dictionary");
  }
  const problems: string[] = [];
  for (const key of Object.keys(body)) {
    if (!["content", "prompt", "count", "advanced"].includes(key)) {
      problems.push(`${key}: Extra inputs are not permitted`);
    }
  }
  if (typeof body.content !== "string") problems.push("content: Input should be a valid string");
  if (typeof body.prompt !== "string") problems.push("prompt: Input should be a valid string");
  if (!isInteger(body.count)) problems.push("count: Input should be a valid integer");
  if (body.advanced !== undefined) {
    if (!isRecord(body.advanced)) {
      problems.push("advanced: Input should be a valid dictionary");
    } else {
      for (const [key, value] of Object.entries(body.advanced)) {
        const check = ADVANCED_FIELDS[key];
        if (!check) problems.push(`advanced.${key}: Extra inputs are not permitted`);
        else if (!check(value)) problems.push(`advanced.${key}: Input is not valid`);
      }
    }
  }
  if (problems.length > 0) {
    throw new HttpError(422, problems.join("; "));
  }
  return body as unknown as JobRequest;
}

/** Refuse what the job manager refuses, in the same order: a failure is a 400. */
function checkJobRequest(request: JobRequest, seed: number, parameters: RunParameters): void {
  const refuse = (detail: string): never => {
    throw new HttpError(400, detail);
  };
  if (request.count < 1 || request.count > MAX_COUNT) {
    refuse(`The number of images must be between 1 and ${MAX_COUNT}, got ${request.count}`);
  }
  if (!request.prompt.trim()) refuse("The prompt must not be empty");
  if (seed < 0 || seed > MAX_SEED) {
    refuse(`The seed must be between 0 and ${MAX_SEED}, got ${seed}`);
  }
  if (parameters.steps < 1) {
    refuse(`The number of steps must be at least 1, got ${parameters.steps}`);
  }
  if (!request.content) refuse("QR content must not be empty");
  if (!(parameters.ec in CONTENT_BYTES)) {
    refuse(`Unknown error correction level '${parameters.ec}', expected one of L, M, Q, H`);
  }
  if (Buffer.byteLength(request.content, "utf8") > CONTENT_BYTES[parameters.ec]) {
    refuse("This content needs a QR canvas above the limit of 1024 px. Use shorter content.");
  }
}

function sendJson(response: ServerResponse, status: number, value: unknown): void {
  response.writeHead(status, { "content-type": "application/json" });
  response.end(JSON.stringify(value));
}

function readBody(request: IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    request.on("error", reject);
  });
}

async function readJson(request: IncomingMessage): Promise<unknown> {
  const text = await readBody(request);
  try {
    return JSON.parse(text);
  } catch {
    throw new HttpError(422, "body: JSON decode error");
  }
}

export class FakeBackend {
  private readonly server: Server;
  private readonly routes: Route[] = [];
  private readonly timers = new Set<NodeJS.Timeout>();
  private readonly openStreams = new Set<ServerResponse>();
  private options: FakeOptions = { ...DEFAULT_OPTIONS };
  private runs = new Map<string, Run>();
  private jobs = new Map<string, FakeJob>();
  private queue: FakeJob[] = [];
  private setup: FakeJob | null = null;
  private nextScore = 0;
  private generationTimer: NodeJS.Timeout | null = null;
  private readonly pngs = new Map<number, Buffer>();

  constructor() {
    this.declareRoutes();
    this.server = createServer((request, response) => void this.dispatch(request, response));
  }

  /** Listen on this machine only. Port 0 picks a free port. Returns the base URL. */
  listen(port: number = DEFAULT_PORT): Promise<string> {
    return new Promise((resolve, reject) => {
      this.server.once("error", reject);
      this.server.listen(port, HOST, () => {
        const address = this.server.address();
        if (address === null || typeof address === "string") {
          reject(new Error("The fake backend has no address"));
          return;
        }
        resolve(`http://${address.address}:${address.port}`);
      });
    });
  }

  close(): Promise<void> {
    this.clearState();
    return new Promise((resolve) => {
      this.server.close(() => resolve());
      this.server.closeAllConnections();
    });
  }

  private clearState(): void {
    for (const timer of this.timers) clearTimeout(timer);
    this.timers.clear();
    this.generationTimer = null;
    for (const stream of this.openStreams) stream.destroy();
    this.openStreams.clear();
    this.runs = new Map();
    this.jobs = new Map();
    this.queue = [];
    this.setup = null;
    this.nextScore = 0;
  }

  private reset(options: Partial<FakeOptions>): void {
    this.clearState();
    this.options = { ...DEFAULT_OPTIONS, ...options };
    for (const seeded of this.options.runs) {
      this.addSeedRun(seeded);
    }
  }

  private addSeedRun(seeded: SeedRun): void {
    const parameters: RunParameters = { ...DEFAULTS, ec: "H" };
    const run: Run = {
      id: runIdFrom(seeded.created_at),
      content: seeded.content ?? "https://example.com",
      prompt: seeded.prompt ?? "a quiet forest",
      count: seeded.successfulReads.length,
      parameters,
      created_at: seeded.created_at,
      images: [],
    };
    seeded.successfulReads.forEach((successful, index) => {
      run.images.push(this.buildImage(run, `${pad(index, 3)}`, 1000 + index, successful, parameters));
    });
    run.images.sort(compareImages);
    this.runs.set(run.id, run);
  }

  private buildImage(
    run: Run,
    id: string,
    seed: number,
    successful: number,
    parameters: RunImage["parameters"],
  ): RunImage {
    const report = buildReport(run.content, successful);
    return {
      id,
      run_id: run.id,
      url: `/api/runs/${run.id}/images/${id}/file`,
      score: report.score,
      report,
      seed,
      improved_from: id.endsWith("-improved") ? id.replace(/-improved$/, "") : null,
      parameters,
      duration_seconds: 88.8,
    };
  }

  private saveImage(run: Run, image: RunImage): void {
    run.images = run.images.filter((other) => other.id !== image.id);
    run.images.push(image);
    run.images.sort(compareImages);
  }

  private takeSuccessfulReads(): number {
    const list = this.options.successfulReads;
    const value = list[this.nextScore % list.length];
    this.nextScore += 1;
    return value;
  }

  private createJob(run_id: string, plan: PlannedEvent[]): FakeJob {
    const job: FakeJob = {
      id: randomBytes(8).toString("hex"),
      run_id,
      plan,
      events: [],
      streams: new Set(),
      allowance: this.options.hold ? 0 : Infinity,
      started: false,
      finished: false,
      generated: new Set(),
    };
    this.jobs.set(job.id, job);
    return job;
  }

  private enqueue(job: FakeJob): void {
    this.queue.push(job);
    this.schedule();
  }

  private readyEvent(index: number, run: Run, image: RunImage): PlannedEvent {
    return {
      event: { type: "image_ready", image },
      apply: () => this.saveImage(run, image),
      readyIndex: index,
    };
  }

  private progress(index: number, step: number, total_steps: number): PlannedEvent {
    return {
      event: { type: "progress", image_index: index, step, total_steps },
      generatedIndex: step === total_steps ? index : undefined,
    };
  }

  /** The events of a batch. As on the real worker, an image is scored while the next one starts. */
  private generationPlan(run: Run, firstSeed: number): PlannedEvent[] {
    const { failAfterImages } = this.options;
    const imageCount = failAfterImages === null ? run.count : Math.min(run.count, failAfterImages);
    const steps = run.parameters.steps;
    const plan: PlannedEvent[] = [{ event: { type: "job_started", total: run.count } }];
    let previous: PlannedEvent | null = null;
    for (let index = 0; index < imageCount; index += 1) {
      for (let step = 1; step <= steps; step += 1) {
        plan.push(this.progress(index, step, steps));
        if (step === 1 && previous) {
          plan.push(previous);
          previous = null;
        }
      }
      const seed = (firstSeed + index) % (MAX_SEED + 1);
      const image = this.buildImage(
        run,
        pad(index, 3),
        seed,
        this.takeSuccessfulReads(),
        run.parameters,
      );
      previous = this.readyEvent(index, run, image);
    }
    if (previous) plan.push(previous);
    plan.push({
      event:
        failAfterImages !== null && failAfterImages < run.count
          ? { type: "job_error", message: this.options.errorMessage }
          : { type: "job_done" },
    });
    return plan;
  }

  private improvementPlan(run: Run, source: RunImage): PlannedEvent[] {
    const image = this.buildImage(
      run,
      `${source.id}-improved`,
      source.seed,
      source.report.successful_reads + 2,
      { ...source.parameters, improvement: IMPROVEMENT },
    );
    const plan: PlannedEvent[] = [{ event: { type: "job_started", total: 1 } }];
    if (this.options.improvementError !== null) {
      plan.push(this.progress(0, 1, IMPROVEMENT.iterations), {
        event: { type: "job_error", message: this.options.improvementError },
      });
      return plan;
    }
    for (let step = 1; step <= IMPROVEMENT.iterations; step += 1) {
      plan.push(this.progress(0, step, IMPROVEMENT.iterations));
    }
    plan.push(this.readyEvent(0, run, image), { event: { type: "job_done" } });
    return plan;
  }

  private later(action: () => void): NodeJS.Timeout {
    const timer = setTimeout(() => {
      this.timers.delete(timer);
      action();
    }, this.options.delayMs);
    this.timers.add(timer);
    return timer;
  }

  /** Play the job at the head of the queue, one event at a time: there is one GPU. */
  private schedule(): void {
    if (this.generationTimer !== null) return;
    const job = this.queue[0];
    if (!job || job.allowance <= 0) return;
    this.generationTimer = this.later(() => {
      this.generationTimer = null;
      job.allowance -= 1;
      this.emitNext(job);
      this.schedule();
    });
  }

  private emitNext(job: FakeJob): void {
    const planned = job.plan.shift();
    if (!planned) return;
    job.started = true;
    if (planned.generatedIndex !== undefined) job.generated.add(planned.generatedIndex);
    planned.apply?.();
    this.emit(job, planned.event);
  }

  private emit(job: FakeJob, event: StreamEvent): void {
    job.events.push(event);
    for (const stream of job.streams) {
      stream.write(`data: ${JSON.stringify(event)}\n\n`);
    }
    if (LAST_EVENTS.has(event.type)) {
      job.finished = true;
      this.queue = this.queue.filter((other) => other !== job);
      for (const stream of job.streams) {
        this.openStreams.delete(stream);
        stream.end();
      }
      job.streams.clear();
    }
  }

  private cancel(job: FakeJob): boolean {
    if (job.finished) return false;
    if (!job.started) {
      job.plan = [];
      this.emit(job, { type: "job_cancelled" });
      this.schedule();
      return true;
    }
    // The images already generated are still scored and saved. The others are dropped.
    job.plan = [
      ...job.plan.filter(
        (planned) => planned.readyIndex !== undefined && job.generated.has(planned.readyIndex),
      ),
      { event: { type: "job_cancelled" } },
    ];
    job.allowance = Infinity;
    this.schedule();
    return true;
  }

  private release(until?: string): number {
    const job = this.queue[0];
    if (!job) return 0;
    if (until === undefined) {
      job.allowance = Infinity;
      this.schedule();
      return job.plan.length;
    }
    if (job.allowance === Infinity) return 0;
    const first = job.allowance;
    const position = job.plan.findIndex(
      (planned, index) => index >= first && planned.event.type === until,
    );
    const released = position === -1 ? job.plan.length - first : position + 1 - first;
    job.allowance = first + released;
    this.schedule();
    return released;
  }

  private followSetup(): FakeJob {
    if (this.setup && !this.setup.finished) return this.setup;
    if (this.options.modelsReady) {
      const ready = this.createJob("", []);
      this.emit(ready, { type: "job_done" });
      return ready;
    }
    const total_bytes = 4_000_000_000;
    const error = this.options.setupError;
    const plan: PlannedEvent[] = [1, 2, 4].map((part) => ({
      event: { type: "download_progress", downloaded_bytes: (total_bytes * part) / 4, total_bytes },
    }));
    plan.push(
      error === null
        ? { event: { type: "job_done" }, apply: () => (this.options.modelsReady = true) }
        : { event: { type: "job_error", message: error }, apply: () => (this.options.setupError = null) },
    );
    const job = this.createJob("", plan);
    this.setup = job;
    const play = () => {
      this.emitNext(job);
      if (job.plan.length > 0) this.later(play);
    };
    this.later(play);
    return job;
  }

  private openStream(job: FakeJob, context: Context): void {
    const { request, response } = context;
    response.writeHead(200, {
      "content-type": "text/event-stream; charset=utf-8",
      "cache-control": "no-store",
      connection: "keep-alive",
    });
    for (const event of job.events) {
      response.write(`data: ${JSON.stringify(event)}\n\n`);
    }
    if (job.finished) {
      response.end();
      return;
    }
    job.streams.add(response);
    this.openStreams.add(response);
    request.on("close", () => {
      job.streams.delete(response);
      this.openStreams.delete(response);
    });
  }

  private findJob(id: string): FakeJob {
    const job = this.jobs.get(id);
    if (!job) throw new HttpError(404, `no such job: ${id}`);
    return job;
  }

  private findRun(id: string): Run {
    if (!RUN_ID.test(id)) throw new HttpError(400, `invalid run id: '${id}'`);
    const run = this.runs.get(id);
    if (!run) throw new HttpError(404, `no such run: ${id}`);
    return run;
  }

  private findImage(runId: string, imageId: string): { run: Run; image: RunImage } {
    if (!RUN_ID.test(runId)) throw new HttpError(400, `invalid run id: '${runId}'`);
    if (!IMAGE_ID.test(imageId)) throw new HttpError(400, `invalid image id: '${imageId}'`);
    const run = this.runs.get(runId);
    const image = run?.images.find((other) => other.id === imageId);
    if (!run || !image) throw new HttpError(404, `no such image: ${runId}/${imageId}`);
    return { run, image };
  }

  private startJob(body: JobRequest): { job_id: string; run_id: string } {
    const advanced: AdvancedOptions = body.advanced ?? {};
    const parameters: RunParameters = {
      steps: advanced.steps ?? DEFAULTS.steps,
      guidance_scale: advanced.guidance_scale ?? DEFAULTS.guidance_scale,
      controlnet_scale: advanced.controlnet_scale ?? DEFAULTS.controlnet_scale,
      negative_prompt: advanced.negative_prompt ?? DEFAULTS.negative_prompt,
      ec: advanced.ec ?? "H",
    };
    const seed = advanced.seed ?? 1234;
    checkJobRequest(body, seed, parameters);

    const created_at = localTimestamp(new Date());
    const run: Run = {
      id: runIdFrom(created_at),
      content: body.content,
      prompt: body.prompt,
      count: body.count,
      parameters,
      created_at,
      images: [],
    };
    this.runs.set(run.id, run);
    const job = this.createJob(run.id, this.generationPlan(run, seed));
    this.enqueue(job);
    return { job_id: job.id, run_id: run.id };
  }

  private listRuns(): Run[] {
    const compare = (a: string, b: string) => (a < b ? 1 : a > b ? -1 : 0);
    return [...this.runs.values()]
      .filter((run) => run.images.length > 0)
      .sort((a, b) => compare(a.created_at, b.created_at) || compare(a.id, b.id));
  }

  private systemStatus(): SystemStatus {
    return {
      ram_gib: 64,
      preset: { name: "32 GB", min_ram_gib: 32, precision: "float32", mps_memory_fraction: 1 },
      models_ready: this.options.modelsReady,
      seconds_per_image: 88.8,
      defaults: { ...DEFAULTS, ec: "H" },
      max_count: MAX_COUNT,
    };
  }

  private serveImage({ params, query, response }: Context): void {
    const { image } = this.findImage(params.run_id, params.image_id);
    // An improved image has the seed of its original, but not the same pixels.
    const colorSeed = image.improved_from === null ? image.seed : image.seed + 7;
    let png = this.pngs.get(colorSeed);
    if (!png) {
      png = buildPng(colorSeed);
      this.pngs.set(colorSeed, png);
    }
    const download = ["1", "true", "on", "yes"].includes(query.get("download") ?? "");
    response.writeHead(200, {
      "content-type": "image/png",
      "content-length": png.length,
      ...(download
        ? { "content-disposition": `attachment; filename="${image.run_id}-${image.id}.png"` }
        : {}),
    });
    response.end(png);
  }

  private route(method: string, path: string, handle: Route["handle"]): void {
    const names: string[] = [];
    const source = path.replace(/\{(\w+)\}/g, (_, name: string) => {
      names.push(name);
      return "([^/]+)";
    });
    this.routes.push({ method, path, pattern: new RegExp(`^${source}$`), names, handle });
  }

  private declareRoutes(): void {
    this.route("POST", "/api/jobs", async ({ request, response }) => {
      sendJson(response, 200, this.startJob(parseJobRequest(await readJson(request))));
    });
    this.route("GET", "/api/jobs/{job_id}/events", (context) => {
      this.openStream(this.findJob(context.params.job_id), context);
    });
    this.route("POST", "/api/jobs/{job_id}/cancel", ({ params, response }) => {
      sendJson(response, 200, { cancelled: this.cancel(this.findJob(params.job_id)) });
    });
    this.route("GET", "/api/runs", ({ response }) => {
      sendJson(response, 200, this.listRuns());
    });
    this.route("GET", "/api/runs/{run_id}", ({ params, response }) => {
      sendJson(response, 200, this.findRun(params.run_id));
    });
    this.route("GET", "/api/runs/{run_id}/images/{image_id}/file", (context) => {
      this.serveImage(context);
    });
    this.route("POST", "/api/runs/{run_id}/images/{image_id}/improve", ({ params, response }) => {
      const { run, image } = this.findImage(params.run_id, params.image_id);
      if (image.id.endsWith("-improved")) {
        throw new HttpError(400, "This image is already an improved version: improve its original");
      }
      const job = this.createJob(run.id, this.improvementPlan(run, image));
      this.enqueue(job);
      sendJson(response, 200, { job_id: job.id });
    });
    this.route("GET", "/api/system", ({ response }) => {
      sendJson(response, 200, this.systemStatus());
    });
    this.route("GET", "/api/setup/events", (context) => {
      this.openStream(this.followSetup(), context);
    });

    this.route("POST", "/__fake/reset", async ({ request, response }) => {
      const text = await readBody(request);
      this.reset(text ? (JSON.parse(text) as Partial<FakeOptions>) : {});
      sendJson(response, 200, { ok: true });
    });
    this.route("POST", "/__fake/release", async ({ request, response }) => {
      const text = await readBody(request);
      const { until } = (text ? JSON.parse(text) : {}) as { until?: string };
      sendJson(response, 200, { released: this.release(until) });
    });
    this.route("POST", "/__fake/drop", ({ response }) => {
      for (const stream of this.openStreams) stream.destroy();
      sendJson(response, 200, { ok: true });
    });
    this.route("GET", "/__fake/routes", ({ response }) => {
      sendJson(
        response,
        200,
        this.routes
          .filter((route) => route.path.startsWith("/api/"))
          .map(({ method, path }) => ({ method, path })),
      );
    });
  }

  /** The cross-origin rules of the backend: only the frontend, only these methods and headers. */
  private applyCors(request: IncomingMessage, response: ServerResponse): boolean {
    const origin = request.headers.origin;
    const allowed = origin === FRONTEND_ORIGIN;
    if (origin === undefined) return false;
    if (request.method === "OPTIONS" && request.headers["access-control-request-method"]) {
      const method = request.headers["access-control-request-method"];
      const methodAllowed = method === "GET" || method === "POST";
      const asked = request.headers["access-control-request-headers"];
      const headersAllowed =
        asked === undefined ||
        asked.split(",").every((header) => header.trim().toLowerCase() === "content-type");
      const accepted = allowed && methodAllowed && headersAllowed;
      response.writeHead(accepted ? 200 : 400, {
        "content-type": "text/plain; charset=utf-8",
        vary: "Origin",
        "access-control-allow-methods": "GET, POST",
        "access-control-max-age": "600",
        "access-control-allow-headers": "Accept, Accept-Language, Content-Language, Content-Type",
        ...(allowed ? { "access-control-allow-origin": FRONTEND_ORIGIN } : {}),
      });
      response.end(accepted ? "OK" : "Disallowed CORS request");
      return true;
    }
    if (allowed) {
      response.setHeader("access-control-allow-origin", FRONTEND_ORIGIN);
      response.setHeader("vary", "Origin");
    }
    return false;
  }

  private async dispatch(request: IncomingMessage, response: ServerResponse): Promise<void> {
    if (this.applyCors(request, response)) return;
    const url = new URL(request.url ?? "/", `http://${HOST}`);
    try {
      const matching = this.routes
        .map((route) => ({ route, match: route.pattern.exec(url.pathname) }))
        .filter(({ match }) => match !== null);
      if (matching.length === 0) throw new HttpError(404, "Not Found");
      const found = matching.find(({ route }) => route.method === request.method);
      if (!found) throw new HttpError(405, "Method Not Allowed");
      const params: Record<string, string> = {};
      found.route.names.forEach((name, index) => {
        params[name] = decodeURIComponent(found.match![index + 1]);
      });
      await found.route.handle({ params, query: url.searchParams, request, response });
    } catch (error) {
      if (response.headersSent) {
        response.destroy();
      } else if (error instanceof HttpError) {
        sendJson(response, error.status, { detail: error.message });
      } else {
        sendJson(response, 500, { detail: String(error) });
      }
    }
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.FAKE_BACKEND_PORT ?? DEFAULT_PORT);
  const url = await new FakeBackend().listen(port);
  console.log(`Fake backend on ${url}`);
}
