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
  experimental: {
    /**
     * Le proxy coupe par défaut les corps de requête au-delà de 10 Mo : un DCE plus
     * lourd arrivait tronqué à l'API (connexion coupée, erreur 500). L'API accepte
     * 100 Mo par fichier, plusieurs fichiers par envoi.
     */
    proxyClientMaxBodySize: "250mb",
    /**
     * Délai d'attente de l'API par le proxy (30 s par défaut) : la lecture d'un PDF
     * lourd est synchrone (mesuré : 42 s pour 17 plans scannés de 19 Mo).
     */
    proxyTimeout: 600_000,
  },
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
