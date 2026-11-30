# Dashboard image, three stages.
#
#   spa    - builds the React bundle.
#   prod   - production image (WP0B): nginx running as a non-root user on the
#            unprivileged port 8080, dashboard behind HTTP Basic Auth that is
#            generated at startup from the runtime environment.
#   local  - default target, keeps the local compose workflow working (root
#            nginx on port 80, no basic auth). The production compose file
#            pins `target: prod`.
#
FROM node:22-alpine AS spa

WORKDIR /app
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web/ ./
RUN npm run build


FROM nginxinc/nginx-unprivileged:alpine AS prod

# The entrypoint hashes the dashboard password at startup. The unprivileged
# base image ships neither `mkpasswd` nor the `openssl` CLI, so install one
# explicitly and assert at build time that it is really there: a missing
# hashing tool would otherwise only surface as a crash-looping container.
USER root
RUN apk add --no-cache openssl \
    && command -v openssl \
    && openssl version

COPY --from=spa /app/dist /usr/share/nginx/html
COPY infra/docker/nginx.conf /etc/nginx/conf.d/default.conf
# --chmod keeps the file executable for the non-root user: the base image
# already runs as `nginx`, so a plain chmod would fail with EACCES.
COPY --chmod=0755 infra/docker/web-entrypoint.sh /usr/local/bin/web-entrypoint.sh

USER nginx

EXPOSE 80

ENTRYPOINT ["/usr/local/bin/web-entrypoint.sh"]
CMD ["nginx", "-g", "daemon off;"]


FROM nginx:1.27-alpine AS local

COPY --from=spa /app/dist /usr/share/nginx/html
COPY infra/docker/nginx.conf /etc/nginx/conf.d/default.conf
