"use client";

import { useEffect, useId, useRef } from "react";

import type { Read, ReadStatus, RunImage } from "../lib/api.ts";
import { api } from "../lib/api.ts";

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

export function ImageDetails({ image, onClose }: { image: RunImage; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const { report } = image;
  const readers = report.conditions[0]?.reads.map((read) => read.reader) ?? [];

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
      <div className="grid gap-6 p-6 md:grid-cols-2">
        {/* The backend serves the file itself: next/image would only re-encode it. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={api.imageUrl(image)}
          alt={`Generated image ${image.id}, full size`}
          className="w-full rounded"
        />

        <div className="space-y-4">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 id={titleId} data-testid="details-score" className="text-3xl font-semibold">
                Score {image.score}
              </h2>
              <p className="text-sm text-neutral-600">
                {report.successful_reads} of {report.total_reads} reads succeeded.
              </p>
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
