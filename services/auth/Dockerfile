FROM node:22-alpine AS builder

WORKDIR /app

COPY package*.json ./

RUN npm install

COPY tsconfig.json ./

COPY src ./src

RUN npm run build

FROM node:22-alpine

WORKDIR /app

COPY package*.json ./

RUN npm install --only=production

# Use the AWS-maintained global CA bundle for Amazon DocumentDB TLS validation.
# The bundle includes current and previous AWS RDS/DocumentDB CA roots for rotation.
RUN apk add --no-cache curl \
    && curl --fail --silent --show-error --location \
      https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem \
      --output /app/global-bundle.pem \
    && grep -q -- "-----BEGIN CERTIFICATE-----" /app/global-bundle.pem \
    && apk del curl

COPY --from=builder /app/dist ./dist

CMD [ "node", "dist/index.js" ]
