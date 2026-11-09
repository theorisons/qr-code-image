// The rules of the run form, apart from React so they can be tested on their own.

import type { ErrorCorrection, JobRequest, RunParameters, SystemStatus } from "./api.ts";

export const DEFAULT_COUNT = 2;
const MAX_SEED = 2 ** 32 - 1;

/** ControlNet strength, from Discreet to Readable. */
export const STRENGTH = { min: 1.1, max: 1.5, step: 0.05 };

export const EC_LEVELS: { value: ErrorCorrection; label: string }[] = [
  { value: "L", label: "L (7%)" },
  { value: "M", label: "M (15%)" },
  { value: "Q", label: "Q (25%)" },
  { value: "H", label: "H (30%)" },
];

// Bytes each level holds. Up to `comfortable` the code stays at QR version 4 or below.
// `most` is the largest code the backend accepts, QR version 6 (config.MAX_CANVAS).
export const CONTENT_BYTES: Record<ErrorCorrection, { comfortable: number; most: number }> = {
  L: { comfortable: 78, most: 134 },
  M: { comfortable: 62, most: 106 },
  Q: { comfortable: 46, most: 74 },
  H: { comfortable: 34, most: 58 },
};

// Above these, the form warns that the Mac will be slow. See docs/architecture.md.
export const LOAD_THRESHOLDS = { count: 8, steps: 50, lowRamPresetBelowGib: 32 };

/** What the backend says about this Mac that the load of a run depends on. */
export type MachineLoad = Pick<SystemStatus, "ram_gib" | "preset" | "seconds_per_image">;

/** Inputs hold text, so what is being typed stays as it is until the form is sent. */
export interface FormValues {
  content: string;
  prompt: string;
  count: string;
  controlnet_scale: string;
  ec: ErrorCorrection;
  steps: string;
  guidance_scale: string;
  negative_prompt: string;
  seed: string;
}

export type FormErrors = Partial<Record<keyof FormValues, string>>;

/** The fields inside the Advanced section. */
export const ADVANCED_FIELDS: (keyof FormValues)[] = [
  "controlnet_scale",
  "ec",
  "steps",
  "guidance_scale",
  "negative_prompt",
  "seed",
];

export function initialValues(defaults: RunParameters): FormValues {
  return {
    content: "",
    prompt: "",
    count: String(DEFAULT_COUNT),
    controlnet_scale: String(defaults.controlnet_scale),
    ec: defaults.ec,
    steps: String(defaults.steps),
    guidance_scale: String(defaults.guidance_scale),
    negative_prompt: defaults.negative_prompt,
    seed: "",
  };
}

function wholeNumber(text: string): number | null {
  return /^\d+$/.test(text.trim()) ? Number(text) : null;
}

/** Return a message for each field that blocks submission. */
export function checkForm(values: FormValues, maxCount: number): FormErrors {
  const errors: FormErrors = {};
  if (!values.content.trim()) {
    errors.content = "Enter the content the QR code should hold.";
  }
  if (!values.prompt.trim()) {
    errors.prompt = "Enter a prompt describing the image.";
  }
  const count = wholeNumber(values.count);
  if (count === null || count < 1 || count > maxCount) {
    errors.count = `Enter a number of images between 1 and ${maxCount}.`;
  }
  const steps = wholeNumber(values.steps);
  if (steps === null || steps < 1) {
    errors.steps = "Enter a whole number of steps, at least 1.";
  }
  const guidance = values.guidance_scale.trim() === "" ? NaN : Number(values.guidance_scale);
  if (!Number.isFinite(guidance) || guidance < 0) {
    errors.guidance_scale = "Enter a guidance of 0 or more.";
  }
  if (values.seed.trim() !== "") {
    const seed = wholeNumber(values.seed);
    if (seed === null || seed > MAX_SEED) {
      errors.seed = `Enter a seed between 0 and ${MAX_SEED}, or leave it empty.`;
    }
  }
  return errors;
}

/** Call only on values `checkForm` accepts. Without a seed, the backend picks one. */
export function toJobRequest(values: FormValues): JobRequest {
  return {
    content: values.content.trim(),
    prompt: values.prompt.trim(),
    count: Number(values.count),
    advanced: {
      steps: Number(values.steps),
      guidance_scale: Number(values.guidance_scale),
      controlnet_scale: Number(values.controlnet_scale),
      negative_prompt: values.negative_prompt,
      ec: values.ec,
      ...(values.seed.trim() === "" ? {} : { seed: Number(values.seed) }),
    },
  };
}

/** A warning about the length of the content, or null when it is fine. */
export function contentWarning(content: string, ec: ErrorCorrection): string | null {
  const bytes = new TextEncoder().encode(content.trim()).length;
  const { comfortable, most } = CONTENT_BYTES[ec];
  if (bytes > most) {
    // "Probably": digits and capitals are packed tighter than bytes.
    return `This content is too long for error correction ${ec} (${bytes} of ${most} bytes) and will probably be refused. Shorten it or lower the error correction.`;
  }
  if (bytes > comfortable) {
    return `This content is long (${bytes} bytes), so the QR code gets denser and harder to hide. Shorter content gives better images.`;
  }
  return null;
}

function usableCount(values: FormValues, maxCount: number): number | null {
  const count = wholeNumber(values.count);
  return count !== null && count >= 1 && count <= maxCount ? count : null;
}

function usableSteps(values: FormValues): number | null {
  const steps = wholeNumber(values.steps);
  return steps !== null && steps >= 1 ? steps : null;
}

/**
 * Seconds of generation for this run, or null when the form or the Mac gives no basis for one.
 * `seconds_per_image` was measured at the default steps, and the time follows the steps.
 */
export function estimateSeconds(
  values: FormValues,
  defaults: RunParameters,
  machine: MachineLoad,
  maxCount: number,
): number | null {
  const count = usableCount(values, maxCount);
  const steps = usableSteps(values);
  if (count === null || steps === null || machine.seconds_per_image === null) {
    return null;
  }
  return (count * machine.seconds_per_image * steps) / defaults.steps;
}

/** A duration as the form shows it. The measured times vary too much for a finer one. */
export function formatDuration(seconds: number): string {
  const unit = seconds < 3600 ? 10 : 60;
  const rounded = Math.round(seconds / unit) * unit;
  if (rounded < 60) {
    return "less than a minute";
  }
  const minutes = Math.floor(rounded / 60);
  if (minutes >= 60) {
    const rest = minutes % 60;
    return `about ${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""}`;
  }
  const rest = rounded % 60;
  return `about ${minutes} min${rest ? ` ${rest} s` : ""}`;
}

/** One message for each thing about this run that would slow the Mac too much. */
export function loadWarnings(
  values: FormValues,
  machine: MachineLoad,
  maxCount: number,
): string[] {
  const warnings: string[] = [];
  const count = usableCount(values, maxCount);
  if (count !== null && count > LOAD_THRESHOLDS.count) {
    warnings.push(
      `${count} images is a large batch, and the Mac will stay slow until it ends. Keep to ${LOAD_THRESHOLDS.count} or fewer if you need the Mac meanwhile.`,
    );
  }
  const steps = usableSteps(values);
  if (steps !== null && steps > LOAD_THRESHOLDS.steps) {
    warnings.push(
      `${steps} steps is a lot: each image takes longer, and the Mac will stay slow until the run ends. Keep to ${LOAD_THRESHOLDS.steps} or fewer if you need the Mac meanwhile.`,
    );
  }
  if (machine.preset === null) {
    warnings.push(
      `This Mac has ${machine.ram_gib} GB of RAM, below what this tool needs, so a run will fail.`,
    );
  } else if (machine.preset.min_ram_gib < LOAD_THRESHOLDS.lowRamPresetBelowGib) {
    warnings.push(
      `This Mac has ${machine.ram_gib} GB of RAM, so a run takes most of it. Close other apps first. The estimate comes from a 64 GB Mac, and a run may take longer here.`,
    );
  }
  return warnings;
}
