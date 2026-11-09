import type { SetupState } from "../lib/setup.ts";
import { setupFraction, setupText } from "../lib/setup.ts";

/** The first-run download: its progress bar, or why it stopped and a way to try again. */
export function ModelSetup({ setup, onRetry }: { setup: SetupState; onRetry: () => void }) {
  return (
    <section
      aria-label="Model download"
      data-testid="setup"
      className="space-y-2 rounded border border-neutral-200 p-3"
    >
      {setup.phase === "failed" ? (
        <>
          <p role="alert" data-testid="setup-error" className="text-sm text-red-700">
            The model download stopped: {setup.message}
          </p>
          <button type="button" onClick={onRetry} className="rounded border px-3 py-1 text-sm">
            Try again
          </button>
        </>
      ) : (
        <>
          <p data-testid="setup-status" className="text-sm text-neutral-600">
            {setupText(setup)}
          </p>
          <progress
            aria-label="Model download progress"
            data-testid="setup-bar"
            value={setupFraction(setup)}
            className="h-2 w-full"
          />
        </>
      )}
      <p className="text-xs text-neutral-500">The form unlocks once the models are on this Mac.</p>
    </section>
  );
}
