# Web app + API gateway (nginx). Routes /api/v1/tracking/* to the tracking service and /api/* to the core API.
FROM node:22-alpine AS build
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
ENV API_UPSTREAM=api:8000 TRACKING_UPSTREAM=tracking:8000 NGINX_RESOLVER=127.0.0.11
COPY infrastructure/docker/nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY infrastructure/docker/nginx/snippets/ /etc/nginx/snippets/
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080
