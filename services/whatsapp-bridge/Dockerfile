FROM node:22-bookworm-slim

ENV NODE_ENV=production
WORKDIR /app

COPY package.json ./
RUN npm install --omit=dev --no-audit --no-fund

COPY src ./src
RUN mkdir -p /app/var && chown -R node:node /app
USER node

EXPOSE 8091
CMD ["node", "src/index.mjs"]
