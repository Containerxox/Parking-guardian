# Parking Guardian frontend.
# Stage 1 builds the React app with Vite. Stage 2 is nginx serving the built files and
# passing /api/ requests on to the backend, so the browser talks to one address only.

# --- Stage 1: build ---
FROM node:22-alpine AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

COPY index.html vite.config.js ./
COPY public ./public
COPY src ./src

# No build argument: the app calls the relative path /api/v1 (same address as the page), so one image works in every
# environment. Vite bakes VITE_* values into the bundle at build time, so never put a secret in one.
RUN npm run build

# --- Stage 2: serve ---
# The unprivileged image runs as a normal user and listens on 8080.
FROM nginxinc/nginx-unprivileged:stable-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
