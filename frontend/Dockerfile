FROM node:26-bookworm-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --include=dev --no-audit --no-fund
COPY . .
RUN npm run build

FROM caddy:2.10-alpine
COPY --from=build /app/dist /srv
COPY deployment/Caddyfile deployment/Caddyfile.production deployment/Caddyfile.common /etc/caddy/
EXPOSE 80 443
