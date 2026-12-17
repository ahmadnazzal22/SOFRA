# SOFRA customer/admin/restaurant frontend (original Next.js app, server build).
# Prepared for the free-tier two-service deployment: this service runs the
# Next.js server (pages + BFF) and reaches the FastAPI backend server-side
# via SOFRA_BACKEND_URL. Not built or deployed yet — see
# docs/FREE_TIER_DEPLOYMENT.md. The repository GitHub Pages deployment
# (static exports) is unaffected by this file.
#
# Build context is the repository root. Sources are copied explicitly so a
# developer machine's node_modules/.next can never leak into the image.

FROM node:26-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY app ./app
COPY public ./public
COPY scripts ./scripts
COPY components ./components
COPY lib ./lib
COPY next.config.ts tsconfig.json proxy.ts ./
RUN npm run build

FROM node:26-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app/package.json /app/package-lock.json ./
RUN npm ci --omit=dev
COPY --from=build /app/.next ./.next
COPY --from=build /app/public ./public
COPY --from=build /app/next.config.ts ./next.config.ts
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:'+(process.env.PORT||3000)+'/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD npm run start -- --hostname 0.0.0.0 --port ${PORT:-3000}
