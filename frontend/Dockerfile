# syntax=docker/dockerfile:1.7
# =============================================================================
# Frontend Next.js (sortie « standalone ») pour l'instance de démonstration.
# Contexte = dossier frontend/ :  docker build -t tendergraph-frontend frontend
# En production, Caddy envoie /api/v1/* directement à l'API ; le serveur Next.js
# appelle l'API par API_INTERNAL_URL pour le rendu côté serveur.
# =============================================================================

FROM node:22.23.4-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

FROM node:22.23.4-alpine AS build
WORKDIR /app
# Les réécritures de next.config.ts sont figées au build : l'URL interne de l'API
# doit être connue ici (nom du service Compose).
ARG API_INTERNAL_URL=http://api:8000
ENV API_INTERNAL_URL=$API_INTERNAL_URL \
    NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22.23.4-alpine
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
