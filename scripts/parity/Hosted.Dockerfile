FROM node:22-bookworm-slim AS node
FROM python:3.13-slim-bookworm

COPY --from=node /usr/local/bin/node /usr/local/bin/node
RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
COPY parity-chromium /usr/local/bin/parity-chromium
RUN chmod 755 /usr/local/bin/parity-chromium && mkdir /inputs /candidate /trusted
