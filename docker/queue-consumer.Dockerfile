FROM tsintaorsl-base AS development

USER root
RUN apt-get update && apt-get install -y curl && \
    curl -sL "https://github.com/google/go-containerregistry/releases/download/v0.19.1/go-containerregistry_Linux_x86_64.tar.gz" > crane.tar.gz && \
    tar -zxvf crane.tar.gz -C /usr/local/bin/ crane && \
    rm crane.tar.gz && \
    curl -sL "https://github.com/foxglove/mcap/releases/latest/download/mcap-linux-amd64" -o /usr/local/bin/mcap && \
    chmod +x /usr/local/bin/mcap && \
    apt-get clean && rm -rf /var/lib/apt/lists/*
USER node

WORKDIR /app/queueConsumer

CMD ["pnpm", "start:dev"]


FROM node:22-slim AS build


RUN corepack enable && corepack prepare pnpm@10.30.3 --activate
RUN pnpm config set registry https://registry.npmmirror.com \
    && pnpm config set fetch-timeout 300000

WORKDIR /app

COPY pnpm-lock.yaml ./
RUN pnpm fetch

COPY . .
RUN pnpm install -r --config.confirmModulesPurge=false

RUN pnpm --filter ./packages/shared build
RUN pnpm --filter ./packages/validation build
RUN pnpm --filter ./packages/api-dto build
RUN pnpm --filter ./packages/backend-common build
RUN NODE_ENV=production pnpm --filter ./queueConsumer build
RUN pnpm deploy --filter=./queueConsumer --prod --legacy /prod/queueConsumer

FROM node:22-slim AS production

RUN apt-get update && apt-get install -y curl ca-certificates && \
    # Install Crane \
    curl -sL "https://github.com/google/go-containerregistry/releases/download/v0.19.1/go-containerregistry_Linux_x86_64.tar.gz" > crane.tar.gz && \
    tar -zxvf crane.tar.gz -C /usr/local/bin/ crane && \
    rm crane.tar.gz && \
    # Install Mcap \
    curl -sL "https://github.com/foxglove/mcap/releases/latest/download/mcap-linux-amd64" -o /usr/local/bin/mcap && \
    chmod +x /usr/local/bin/mcap && \
    # Cleanup \
    apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=build /app/queueConsumer/dist/main.js ./queueConsumer/dist/main.js

WORKDIR /app/queueConsumer

CMD ["node", "dist/main.js"]
