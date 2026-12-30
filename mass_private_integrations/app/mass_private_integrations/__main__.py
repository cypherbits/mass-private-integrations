"""Run the add-on backend with Uvicorn."""

from __future__ import annotations

import logging
import os

import uvicorn

from .main import create_app


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx logs every Docker API and GitHub request at INFO, including the
    # periodic workspace inspection. Keep the add-on log useful.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    uvicorn.run(
        create_app(),
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8099")),
        log_level=os.environ.get("UVICORN_LOG_LEVEL", "info"),
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
