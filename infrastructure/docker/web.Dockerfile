# Q-Studio web application: build the bundle with Node, serve static files with nginx.
#   docker build -f infrastructure/docker/web.Dockerfile -t qstudio-web .
FROM node:22-bookworm-slim AS build
WORKDIR /src
COPY apps/web/package.json apps/web/package-lock.json* apps/web/
RUN cd apps/web && (npm ci || npm install)
COPY packages/design-system packages/design-system
COPY scripts/gen_tokens.mjs scripts/gen_tokens.mjs
COPY brand brand
COPY apps/web apps/web
RUN cd apps/web && npm run build && cp -r ../../brand dist/brand

FROM nginx:1.27-alpine
COPY infrastructure/docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/apps/web/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:8080/nginx-health || exit 1
