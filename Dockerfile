# ── Stage 1: build ────────────────────────────────────────────────────────
FROM node:22-slim AS build
WORKDIR /app

COPY package*.json tsconfig.json ./
COPY greeting_agent/ ./greeting_agent/
COPY app_server.ts ./

RUN npm ci && npm run build

# ── Stage 2: runtime ──────────────────────────────────────────────────────
FROM node:22-slim
WORKDIR /app

COPY package*.json ./
RUN npm ci --omit=dev

COPY --from=build /app/dist ./dist

EXPOSE 8088
CMD ["node", "dist/app_server.js"]
