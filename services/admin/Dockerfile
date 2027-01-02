FROM node:22-alpine AS builder

WORKDIR /app
COPY package*.json ./
RUN npm install
COPY tsconfig.json ./
COPY src ./src
RUN npm run build

FROM node:22-alpine
WORKDIR /app
RUN apk add --no-cache curl \
    && curl --fail --silent --show-error --location --retry 3 \
      https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem \
      -o /app/global-bundle.pem \
    && grep -q -- "-----BEGIN CERTIFICATE-----" /app/global-bundle.pem \
    && apk del curl
COPY package*.json ./
RUN npm install --only=production
COPY --from=builder /app/dist ./dist
CMD [ "node", "dist/index.js" ]
