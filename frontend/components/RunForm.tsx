"use client";

import type { ChangeEvent, FormEvent, ReactNode } from "react";
import { useState } from "react";

import type { JobRequest, RunParameters } from "../lib/api.ts";
import type { FormErrors, FormValues, MachineLoad } from "../lib/run-form.ts";
import {
  ADVANCED_FIELDS,
  checkForm,
  contentWarning,
  EC_LEVELS,
  estimateSeconds,
  formatDuration,
  initialValues,
  loadWarnings,
  STRENGTH,
  toJobRequest,
} from "../lib/run-form.ts";

export type RunStatus = "idle" | "starting" | "running" | "cancelling";

interface RunFormProps {
  defaults: RunParameters;
  maxCount: number;
  status: RunStatus;
  /** Nothing can be changed or started, because the models are not there yet. */
  locked?: boolean;
  /** This Mac, for the time estimate and the load warnings. Without it, the form shows neither. */
  machine?: MachineLoad;
  /** Why the last run could not start or finish. */
  error: string | null;
  onGenerate: (request: JobRequest) => void;
  onCancel: () => void;
}

const INPUT = "w-full rounded border border-neutral-300 bg-white px-3 py-2 text-sm";
const BUTTON = "rounded px-4 py-2 text-sm font-medium disabled:opacity-40";

function Field(props: {
  id: keyof FormValues;
  label: string;
  error?: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1">
      <label htmlFor={props.id} className="block text-sm font-medium">
        {props.label}
      </label>
      {props.children}
      {props.hint && <p className="text-xs text-neutral-500">{props.hint}</p>}
      {props.error && (
        <p role="alert" className="text-sm text-red-700">
          {props.error}
        </p>
      )}
    </div>
  );
}

export function RunForm({
  defaults,
  maxCount,
  status,
  locked = false,
  machine,
  error,
  onGenerate,
  onCancel,
}: RunFormProps) {
  const [values, setValues] = useState(() => initialValues(defaults));
  const [errors, setErrors] = useState<FormErrors>({});
  const [advancedOpen, setAdvancedOpen] = useState(false);

  function change(event: ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) {
    const field = event.target.id as keyof FormValues;
    setValues({ ...values, [field]: event.target.value });
    setErrors({ ...errors, [field]: undefined });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (status !== "idle" || locked) {
      return;
    }
    const found = checkForm(values, maxCount);
    setErrors(found);
    if (Object.keys(found).length > 0) {
      // A message inside a closed section would not be seen.
      if (ADVANCED_FIELDS.some((field) => found[field])) {
        setAdvancedOpen(true);
      }
      return;
    }
    onGenerate(toJobRequest(values));
  }

  const warning = contentWarning(values.content, values.ec);
  const estimate = machine ? estimateSeconds(values, defaults, machine, maxCount) : null;
  const warnings = machine ? loadWarnings(values, machine, maxCount) : [];

  return (
    <form onSubmit={submit} noValidate>
      <fieldset disabled={locked} className="min-w-0 space-y-4">
        <Field id="content" label="Content" error={errors.content} hint="What the QR code holds.">
          <input
            id="content"
            type="text"
            value={values.content}
            onChange={change}
            placeholder="https://example.com"
            className={INPUT}
          />
          {warning && (
            <p role="status" className="text-sm text-amber-700">
              {warning}
            </p>
          )}
        </Field>

        <Field
          id="prompt"
          label="Prompt"
          error={errors.prompt}
          hint="Prompts work best in English."
        >
          <textarea id="prompt" rows={2} value={values.prompt} onChange={change} className={INPUT} />
        </Field>

        <Field id="count" label="Number of images" error={errors.count}>
          <input
            id="count"
            type="number"
            min={1}
            max={maxCount}
            value={values.count}
            onChange={change}
            className={`${INPUT} max-w-32`}
          />
        </Field>

        <details
          open={advancedOpen}
          onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}
          className="rounded border border-neutral-200 p-3"
        >
          <summary className="cursor-pointer text-sm font-medium">Advanced</summary>
          <div className="mt-3 space-y-4">
            <div className="space-y-1">
              <label htmlFor="controlnet_scale" className="block text-sm font-medium">
                QR visibility ({Number(values.controlnet_scale).toFixed(2)})
              </label>
              <input
                id="controlnet_scale"
                type="range"
                min={STRENGTH.min}
                max={STRENGTH.max}
                step={STRENGTH.step}
                value={values.controlnet_scale}
                onChange={change}
                className="w-full"
              />
              <div className="flex justify-between text-xs text-neutral-500">
                <span>Discreet</span>
                <span>Readable</span>
              </div>
            </div>

            <Field id="ec" label="Error correction">
              <select id="ec" value={values.ec} onChange={change} className={INPUT}>
                {EC_LEVELS.map((level) => (
                  <option key={level.value} value={level.value}>
                    {level.label}
                  </option>
                ))}
              </select>
            </Field>

            <Field id="steps" label="Steps" error={errors.steps}>
              <input
                id="steps"
                type="number"
                min={1}
                value={values.steps}
                onChange={change}
                className={INPUT}
              />
            </Field>

            <Field id="guidance_scale" label="Guidance" error={errors.guidance_scale}>
              <input
                id="guidance_scale"
                type="number"
                min={0}
                step={0.5}
                value={values.guidance_scale}
                onChange={change}
                className={INPUT}
              />
            </Field>

            <Field id="negative_prompt" label="Negative prompt">
              <input
                id="negative_prompt"
                type="text"
                value={values.negative_prompt}
                onChange={change}
                className={INPUT}
              />
            </Field>

            <Field id="seed" label="Seed" error={errors.seed} hint="Leave empty for a random seed.">
              <input
                id="seed"
                type="number"
                min={0}
                value={values.seed}
                onChange={change}
                placeholder="Random"
                className={INPUT}
              />
            </Field>
          </div>
        </details>

        {estimate !== null && (
          <p data-testid="run-estimate" className="text-sm text-neutral-600">
            Estimated generation time: {formatDuration(estimate)}
          </p>
        )}

        {warnings.map((text) => (
          <p key={text} role="status" data-testid="load-warning" className="text-sm text-amber-700">
            {text}
          </p>
        ))}

        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}

        <div className="flex gap-3">
          <button
            type="submit"
            disabled={status !== "idle"}
            className={`${BUTTON} bg-neutral-900 text-white`}
          >
            {status === "idle" ? "Generate" : "Generating…"}
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={status !== "running"}
            className={`${BUTTON} border border-neutral-300`}
          >
            {status === "cancelling" ? "Cancelling…" : "Cancel"}
          </button>
        </div>
      </fieldset>
    </form>
  );
}
