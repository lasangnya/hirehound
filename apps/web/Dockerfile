# Hirehound web app (Next.js standalone server).
# Build:  docker build -t hirehound-web apps/web
# Needs at runtime: HIREHOUND_API_URL, HIREHOUND_API_TOKEN (server-side only).

# --- Dependencies (cached until package.json or the lockfile change)
FROM node:26-slim AS deps
# Node 25+ no longer ships corepack: install the pnpm version package.json pins
RUN npm install -g pnpm@10.33.0
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

# --- Build: .next/standalone is a self-contained server with only the files it needs
FROM deps AS build
COPY . .
RUN pnpm build

# --- Runtime: Node + the standalone server, nothing else
FROM node:26-slim
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0
WORKDIR /app
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
