FROM node:22-bookworm-slim AS build
WORKDIR /app
RUN corepack enable && corepack prepare pnpm@10.32.1 --activate
COPY . /app
RUN pnpm install --frozen-lockfile && pnpm --filter @workspace/erp-ui run build
FROM nginx:1.27-alpine
COPY deployment/nginx/docker.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/artifacts/erp-ui/dist/public /usr/share/nginx/html
EXPOSE 80
