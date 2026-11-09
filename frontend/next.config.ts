import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Otherwise `next dev` writes an AGENTS.md here. The project has its own at the root.
  agentRules: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
