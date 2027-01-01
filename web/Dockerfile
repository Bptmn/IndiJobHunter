# The web interface: a static build served by nginx with its security headers, and the API behind
# the same address, under /api/ (docs/deployment.md). The build embeds no address nor key. Each
# image by its tag and its digest, which Dependabot moves when the tag is rebuilt.
FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.31-alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY nginx/security-headers.inc /etc/nginx/conf.d/security-headers.inc
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080
