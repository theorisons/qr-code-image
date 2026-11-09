import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "QR image",
  description: "Generate images hiding a scannable QR code, and score how well each one scans.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
