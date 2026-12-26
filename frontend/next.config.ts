import type { NextConfig } from "next";

// The backend (FastAPI on Render). Every /api/* request to this site is passed through to it, so the
// console's address also serves the official eval API (/api/eval/...), health and the API docs.
const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${API_BASE}/api/:path*` },
      { source: "/docs", destination: `${API_BASE}/docs` },
      { source: "/openapi.json", destination: `${API_BASE}/openapi.json` },
    ];
  },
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
