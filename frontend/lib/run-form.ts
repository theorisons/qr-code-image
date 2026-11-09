// The rules of the run form, apart from React so they can be tested on their own.

import type { ErrorCorrection, JobRequest, RunParameters } from "./api.ts";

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
