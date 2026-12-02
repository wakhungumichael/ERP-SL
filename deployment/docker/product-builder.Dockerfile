# Build the matching backend image first. This runner is private to the authority.
ARG BACKEND_IMAGE=sl-erp-backend:latest
FROM node:22-bookworm-slim AS node-runtime
FROM ${BACKEND_IMAGE}

COPY --from=node-runtime /usr/local /usr/local
RUN corepack enable pnpm && corepack prepare pnpm@10.34.5 --activate && \
    git config --system --add safe.directory /product-source

ENV PRODUCT_PYTHON=/usr/local/bin/python
CMD ["python", "/app/backend/manage.py", "product_release_worker"]
