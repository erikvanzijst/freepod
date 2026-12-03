FROM node:24-alpine AS docs

WORKDIR /docs

COPY docs/package*.json ./
RUN npm ci

COPY docs/ ./
# products/catalog, outside this build context: pass it as a named context,
# `docker buildx build --build-context catalog=products/catalog ui`.
COPY --from=catalog . /catalog/
ENV CATALOG_DIR=/catalog
RUN npm run build

FROM node:24-alpine AS builder

WORKDIR /app

COPY package*.json ./
RUN npm ci

ARG GIT_COMMIT=dev
ENV VITE_GIT_COMMIT=${GIT_COMMIT}

COPY . .
# The app pages' link previews are rendered from the catalog too.
COPY --from=catalog . /catalog/
ENV CATALOG_DIR=/catalog
RUN npm run build

FROM nginx:1.31.9-alpine

ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=${GIT_COMMIT}

COPY --from=builder /app/dist /usr/share/nginx/html
COPY --from=docs /docs/build /usr/share/nginx/html/docs
COPY --from=docs /docs/build-news /usr/share/nginx/news
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
