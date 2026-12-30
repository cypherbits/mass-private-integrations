ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.24
FROM node:24-alpine AS frontend

WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM $BUILD_FROM

ENV MASS_DATA_DIR=/data \
    MASS_STATIC_DIR=/app/static \
    MASS_REQUIRE_INGRESS=true \
    PORT=8099 \
    PYTHONUNBUFFERED=1

RUN apk add --no-cache python3 py3-pip \
    && python3 -m venv /app/venv

WORKDIR /app
COPY app/pyproject.toml /app/pyproject.toml
COPY app/mass_private_integrations /app/mass_private_integrations
RUN /app/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /app/venv/bin/pip install --no-cache-dir /app

COPY --from=frontend /build/dist /app/static
COPY run.sh /run.sh
RUN sed -i 's/\r$//' /run.sh && chmod a+x /run.sh

CMD ["/run.sh"]
