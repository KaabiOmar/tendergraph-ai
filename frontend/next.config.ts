import type { NextConfig } from "next";

/** URL de FastAPI vue du serveur Next.js (jamais exposée au navigateur). */
const API_INTERNAL_URL = (process.env.API_INTERNAL_URL || "http://localhost:8000").replace(/\/+$/, "");

const nextConfig: NextConfig = {
  /** Image Docker minimale (`frontend/Dockerfile`) : `node .next/standalone/server.js`. */
  output: "standalone",
  cacheComponents: true,
  /**
   * Le navigateur appelle l'API sur la même origine (`/api/v1/...`) : le cookie de
   * session (HttpOnly, SameSite=Lax) reste « first-party » et n'est jamais lisible
   * par le JavaScript de la page.
   */
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${API_INTERNAL_URL}/api/v1/:path*` }];
  },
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
