#!/usr/bin/with-contenv bash
set -eu

# S6 starts /run.sh as a legacy service with a minimal environment. with-contenv
# restores the container environment defined in the Dockerfile; these defaults
# keep the script usable when it is run directly as well.
export MASS_DATA_DIR="${MASS_DATA_DIR:-/data}"
export MASS_STATIC_DIR="${MASS_STATIC_DIR:-/app/static}"
export MASS_REQUIRE_INGRESS="${MASS_REQUIRE_INGRESS:-true}"
export PORT="${PORT:-8099}"

mkdir -p "$MASS_DATA_DIR"
exec /app/venv/bin/python -m mass_private_integrations
