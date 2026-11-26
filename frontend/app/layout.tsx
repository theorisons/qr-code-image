import type { Metadata } from "next";

import { Studio } from "../components/Studio.tsx";
import "./globals.css";

export const metadata: Metadata = {
  title: "QR image",
  description: "Generate images hiding a scannable QR code, and score how well each one scans.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>
        <main className="mx-auto max-w-5xl space-y-6 p-6">
          <h1 className="text-2xl font-semibold">QR image</h1>
          {/* Here rather than in a page, so a running job and the form survive every navigation. */}
          <Studio>{children}</Studio>
        </main>
      </body>
    </html>
  );
}
