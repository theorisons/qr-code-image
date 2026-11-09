import { Studio } from "../components/Studio.tsx";

export default function Home() {
  return (
    <main className="mx-auto max-w-5xl space-y-6 p-6">
      <h1 className="text-2xl font-semibold">QR image</h1>
      <Studio />
    </main>
  );
}
