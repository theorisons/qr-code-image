"use client";

import { useEffect, useId, useRef } from "react";

import type { Read, ReadStatus, RunImage } from "../lib/api.ts";
import { api } from "../lib/api.ts";
import type { ImageVersions, ImprovementState } from "../lib/improvement.ts";
import {
  improvementFraction,
  improvementText,
  isImproving,
  sameImage,
} from "../lib/improvement.ts";

const READER_LABELS: Record<string, string> = {
  apple_vision: "Apple Vision",
  zxing: "ZXing",
  wechat: "WeChat",
};

const STATUS_LABELS: Record<ReadStatus, string> = {
  ok: "Read",
  wrong_content: "Wrong content",
  not_found: "Not found",
};

const STATUS_STYLES: Record<ReadStatus, string> = {
  ok: "text-green-700",
  wrong_content: "bg-amber-100 font-medium text-amber-800",
  not_found: "text-neutral-500",
};

function ReadCell({ condition, read }: { condition: string; read: Read }) {
  return (
    <td
      data-testid="read-cell"
      data-condition={condition}
      data-reader={read.reader}
      data-status={read.status}
      className={`border-t border-neutral-200 px-2 py-1 ${STATUS_STYLES[read.status]}`}
    >
      {STATUS_LABELS[read.status]}
      {read.status === "wrong_content" && read.decoded !== null && (
        <span data-testid="read-decoded" className="block text-xs font-normal break-all">
          {read.decoded}
        </span>
      )}
    </td>
  );
}

function Version({ label, image }: { label: "Before" | "After"; image: RunImage }) {
  return (
    <figure data-testid={`comparison-${label.toLowerCase()}`} data-image-id={image.id}>
      {/* The backend serves the file itself: next/image would only re-encode it. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={api.imageUrl(image)} alt={`${label} the improvement, image ${image.id}`} className="w-full rounded" />
      <figcaption data-testid="comparison-score" className="mt-1 text-lg font-semibold">
        {label}: score {image.score}
      </figcaption>
    </figure>
  );
}

function ImproveControls({
  image,
  hasImproved,
  improvement,
  onImprove,
  onCancel,
}: {
  image: RunImage;
  hasImproved: boolean;
  improvement: ImprovementState | null;
  onImprove: () => void;
  onCancel: () => void;
}) {
  const busy = isImproving(improvement);
  const mine = improvement !== null && sameImage(improvement.source, image) ? improvement : null;
  const working = mine !== null && busy;

  return (
    <div data-testid="improve-controls" className="space-y-2">
      {mine && (
        <p data-testid="improve-status" className="text-sm text-neutral-600">
          {improvementText(mine)}
        </p>
      )}
      {mine?.message && (
        <p role="alert" data-testid="improve-error" className="text-sm text-red-700">
          {mine.message}
        </p>
      )}
      {working && (
        <div className="flex items-center gap-3">
          <progress
            aria-label="Improvement progress"
            value={improvementFraction(mine)}
            className="h-2 flex-1"
          />
          <button
            type="button"
            onClick={onCancel}
            disabled={mine.phase !== "running"}
            className="rounded border px-3 py-1 text-sm disabled:opacity-50"
          >
            Cancel
          </button>
        </div>
      )}
      {!working && !hasImproved && (
        <button
          type="button"
          onClick={onImprove}
          disabled={busy}
          className="rounded border border-neutral-900 px-4 py-2 text-sm font-medium disabled:opacity-50"
        >
          Improve
        </button>
      )}
      {busy && mine === null && !hasImproved && (
        <p className="text-sm text-neutral-600">Another image is being improved.</p>
      )}
    </div>
  );
}

export function ImageDetails({
  image,
  onClose,
  versions,
  improvement = null,
  onImprove = () => {},
  onCancelImprovement = () => {},
}: {
  image: RunImage;
  onClose: () => void;
  /** Both versions of this image, as far as they are known. */
  versions?: ImageVersions;
  improvement?: ImprovementState | null;
  onImprove?: () => void;
  onCancelImprovement?: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const { report } = image;
  const readers = report.conditions[0]?.reads.map((read) => read.reader) ?? [];
  const before = versions?.original ?? null;
  const after = versions?.improved ?? null;
  const comparing = before !== null && after !== null;

  // Opening has no attribute that would also trap the focus: only showModal() does.
  useEffect(() => {
    if (dialog.current && !dialog.current.open) {
      dialog.current.showModal();
    }
  }, []);

  // Every way out goes through the browser's close, which gives the focus back to the image.
  const close = () => dialog.current?.close();

  return (
    <dialog
      ref={dialog}
      aria-labelledby={titleId}
      data-testid="image-details"
      onClose={onClose}
      onClick={(event) => {
        // The content fills the dialog, so only the backdrop is the dialog itself.
        if (event.target === event.currentTarget) {
          close();
        }
      }}
      className="m-auto max-h-[90vh] w-11/12 max-w-5xl rounded-lg bg-white text-neutral-900 backdrop:bg-black/60"
    >
      {comparing && (
        <div data-testid="comparison" className="grid grid-cols-2 gap-4 px-6 pt-6">
          <Version label="Before" image={before} />
          <Version label="After" image={after} />
        </div>
      )}
      <div className={comparing ? "p-6" : "grid gap-6 p-6 md:grid-cols-2"}>
        {!comparing && (
          <>
            {/* The backend serves the file itself: next/image would only re-encode it. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={api.imageUrl(image)}
              alt={`Generated image ${image.id}, full size`}
              className="w-full rounded"
            />
          </>
        )}

        <div className="space-y-4">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 id={titleId} data-testid="details-score" className="text-3xl font-semibold">
                Score {image.score}
              </h2>
              <p className="text-sm text-neutral-600">
                {report.successful_reads} of {report.total_reads} reads succeeded.
              </p>
              {comparing && (
                <p data-testid="details-version" className="text-sm text-neutral-600">
                  These reads are those of the {image.improved_from ? "improved" : "original"} image.
                </p>
              )}
            </div>
            <button type="button" onClick={close} className="rounded border px-3 py-1 text-sm">
              Close
            </button>
          </div>

          <p className="text-sm break-all">
            <span className="text-neutral-600">Expected content: </span>
            {report.expected}
          </p>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr>
                  <th scope="col" className="px-2 py-1 font-medium">
                    Condition
                  </th>
                  {readers.map((reader) => (
                    <th key={reader} scope="col" className="px-2 py-1 font-medium">
                      {READER_LABELS[reader] ?? reader}
                    </th>
                  ))}
                  <th scope="col" className="px-2 py-1 font-medium">
                    Passed
                  </th>
                </tr>
              </thead>
              <tbody>
                {report.conditions.map((condition) => (
                  <tr key={condition.name} data-testid="condition-row" data-condition={condition.name}>
                    <th scope="row" className="border-t border-neutral-200 px-2 py-1 font-normal">
                      {condition.label}
                    </th>
                    {condition.reads.map((read) => (
                      <ReadCell key={read.reader} condition={condition.name} read={read} />
                    ))}
                    <td className="border-t border-neutral-200 px-2 py-1">
                      {condition.passed}/{condition.total}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {!image.improved_from && (
            <ImproveControls
              image={image}
              hasImproved={after !== null}
              improvement={improvement}
              onImprove={onImprove}
              onCancel={onCancelImprovement}
            />
          )}

          <a
            href={api.downloadUrl(image)}
            download
            data-testid="details-download"
            className="inline-block rounded bg-neutral-900 px-4 py-2 text-sm font-medium text-white"
          >
            Download full-resolution PNG
          </a>
        </div>
      </div>
    </dialog>
  );
}
