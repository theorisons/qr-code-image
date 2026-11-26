import type { ReactNode } from "react";

import { RunView } from "../../../components/History.tsx";

// A layout rather than a page, so that opening and closing an image of the run, which only
// changes the page below, neither loads the run again nor resets it.
export default function RunLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <RunView />
      {children}
    </>
  );
}
