# Builds the page, then serves the built files. Node is not in the final image.
FROM node:24-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Written into the built files, so they are build arguments, not runtime settings. Nothing secret.
ARG VITE_API_URL=http://127.0.0.1:8000
ARG VITE_DEMO_ACCOUNTS=false
ENV VITE_API_URL=$VITE_API_URL VITE_DEMO_ACCOUNTS=$VITE_DEMO_ACCOUNTS
RUN npm run build
# "/api" is on the page's own address, which 'self' covers already.
RUN case "$VITE_API_URL" in /*) origin="";; *) origin=" $VITE_API_URL";; esac; sed -i "s# API_ORIGIN;#$origin;#" nginx.conf

FROM nginxinc/nginx-unprivileged:1.29-alpine
COPY --from=build /app/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
