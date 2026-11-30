FROM node:26-alpine AS builder
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .

# Vite bakes VITE_* vars at build time — pass them as build args.
# CLERK_PUBLISHABLE_KEY is intentionally excluded here; it is injected
# at container startup via docker-entrypoint.sh so the image is key-agnostic.
ARG VITE_API_URL=""
ARG VITE_APP_ENV="dev"
ARG VITE_DEV_BANNER_COLOR=""
ARG VITE_CLERK_SIGN_IN_URL="/login"
ARG VITE_CLERK_SIGN_UP_URL="/register"
ARG VITE_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL="/home"
ARG VITE_CLERK_SIGN_UP_FALLBACK_REDIRECT_URL="/home"
ARG VITE_SENTRY_ENV_OVERRIDE=""
ARG CODECOV_TOKEN=""
ENV VITE_API_URL=$VITE_API_URL
ENV VITE_APP_ENV=$VITE_APP_ENV
ENV VITE_SENTRY_ENV_OVERRIDE=$VITE_SENTRY_ENV_OVERRIDE
ENV CODECOV_TOKEN=$CODECOV_TOKEN
ENV VITE_DEV_BANNER_COLOR=$VITE_DEV_BANNER_COLOR
ENV VITE_CLERK_SIGN_IN_URL=$VITE_CLERK_SIGN_IN_URL
ENV VITE_CLERK_SIGN_UP_URL=$VITE_CLERK_SIGN_UP_URL
ENV VITE_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL=$VITE_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL
ENV VITE_CLERK_SIGN_UP_FALLBACK_REDIRECT_URL=$VITE_CLERK_SIGN_UP_FALLBACK_REDIRECT_URL

RUN npm run build

# Pinned by version + digest (reproducible). Dependabot (docker, /frontend) refreshes the digest
# on same-version rebuilds and bumps stable releases; mainline (odd) minors are ignored.
FROM nginx:1.31.10-alpine@sha256:7fc0fb4af7bf006aeb31aea88069976060f8f0a0a86b667126742cc17f4e31ae
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh
ENTRYPOINT ["/docker-entrypoint.sh"]
