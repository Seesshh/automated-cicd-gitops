# Build the SPA once on the build platform (no emulation needed for arm64),
# then serve it with unprivileged nginx, which also proxies /api to the backend.

FROM --platform=$BUILDPLATFORM node:26-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG GIT_SHA=unknown
ENV VITE_APP_VERSION=${GIT_SHA}
RUN npx vite build

FROM nginxinc/nginx-unprivileged:stable-alpine AS runtime
ARG GIT_SHA=unknown
LABEL org.opencontainers.image.title="pipeline-dashboard-frontend" \
      org.opencontainers.image.revision="${GIT_SHA}"
ENV BACKEND_UPSTREAM=http://backend:8000
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
