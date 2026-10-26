# Standalone web image. Not referenced by infra/docker-compose.yml yet: the
# web service is added in T6. Build context is the repository root:
#   docker build -f infra/docker/web.Dockerfile -t ai-incident-investigator-web .
FROM node:22-alpine AS build

WORKDIR /app
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
