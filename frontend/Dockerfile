# syntax=docker/dockerfile:1
# Frontend image: multi-stage build, frozen lockfile, unprivileged nginx on port 8080.
FROM node:22-alpine AS builder

WORKDIR /app

ENV CI=true

RUN npm install -g pnpm@9

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

COPY . .
RUN pnpm run build

FROM nginx:1.27-alpine AS runner

ENV NGINX_ENTRYPOINT_QUIET_LOGS=1

# Prepare an unprivileged runtime: the bundled `nginx` user owns cache/run paths and
# listens on 8080 (>=1024) so no capabilities or root user are required.
RUN rm -f /etc/nginx/conf.d/default.conf \
    && chown -R nginx:nginx /var/cache/nginx /var/run \
    && touch /var/run/nginx.pid \
    && chown nginx:nginx /var/run/nginx.pid

# --chmod keeps the config world-readable regardless of the host umask: the
# runtime uses the unprivileged `nginx` user, which cannot read 0600 files.
COPY --chmod=0644 nginx.conf /etc/nginx/conf.d/default.conf
COPY --chmod=0755 --from=builder /app/dist /usr/share/nginx/html

EXPOSE 8080

USER nginx

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1

CMD ["nginx", "-g", "daemon off;"]
