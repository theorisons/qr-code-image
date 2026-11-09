import type { RunImage } from "../lib/api.ts";
import { api } from "../lib/api.ts";
import type { GalleryState } from "../lib/gallery.ts";
import { progressFraction, progressText } from "../lib/gallery.ts";

export function Gallery({
  gallery,
  onOpen,
}: {
  gallery: GalleryState;
  onOpen: (image: RunImage, images: RunImage[]) => void;
}) {
  return (
    <section aria-label="Results" className="space-y-4">
      <div className="space-y-1">
        <p data-testid="gallery-progress" className="text-sm text-neutral-600">
          {progressText(gallery)}
        </p>
        {gallery.phase === "running" && (
          <progress
            aria-label="Generation progress"
            value={progressFraction(gallery)}
            className="h-2 w-full"
          />
        )}
      </div>

      <ol aria-label="Images, best score first" className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {gallery.images.map((image) => (
          <li
            key={image.id}
            data-testid="gallery-image"
            data-image-id={image.id}
            className="overflow-hidden rounded border border-neutral-200"
          >
            <button
              type="button"
              onClick={() => onOpen(image, gallery.images)}
              className="block w-full cursor-pointer text-left hover:bg-neutral-100"
            >
              {/* The backend serves the file itself: next/image would only re-encode it. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={api.imageUrl(image)}
                alt={`Generated image ${image.id}`}
                className="aspect-square w-full object-cover"
              />
              {/* The tag is drawn by CSS: the text of the tile stays its score. */}
              <span
                className={`block px-2 py-1 text-sm font-medium ${
                  image.improved_from
                    ? "after:ml-2 after:text-emerald-700 after:content-['Improved']"
                    : ""
                }`}
              >
                Score {image.score}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}
