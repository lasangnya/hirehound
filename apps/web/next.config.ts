import path from "node:path";

import { loadEnvConfig } from "@next/env";
import type { NextConfig } from "next";

// One .env for the whole repo (decided in Phase 0): load the root one too, so
// HIREHOUND_API_URL and HIREHOUND_API_TOKEN come from the same file as the API's.
// Real environment variables (Docker, Cloud Run) still win. forceReload (4th
// argument): Next.js has already loaded apps/web's own .env files by now, and
// without it @next/env would return that cached result instead of the root's.
loadEnvConfig(path.resolve(__dirname, "../.."), process.env.NODE_ENV !== "production", console, true);

const nextConfig: NextConfig = {
  // A self-contained server in .next/standalone, for a small Docker image
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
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
