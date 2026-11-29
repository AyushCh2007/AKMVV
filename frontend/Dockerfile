FROM node:24-alpine AS build

WORKDIR /app
ENV SCARF_ANALYTICS=false
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build
RUN mkdir -p dist/api-doc-assets \
    && cp node_modules/swagger-ui-dist/swagger-ui-bundle.js node_modules/swagger-ui-dist/swagger-ui.css \
          node_modules/swagger-ui-dist/favicon-32x32.png dist/api-doc-assets/ \
    && cp node_modules/redoc/bundles/redoc.standalone.js dist/api-doc-assets/

FROM nginx:1.28-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
