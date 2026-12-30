#!/bin/sh
set -eu

mkdir -p "${MASS_DATA_DIR:-/data}"
exec /app/venv/bin/python -m mass_private_integrations
