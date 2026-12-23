"""Run the service: `python -m presence`."""

import logging
import os
import threading
from pathlib import Path

from waitress import serve

from .api import create_app
from .service import Service
from .tracker import Settings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    env = os.environ.get
    settings = Settings(
        depart_after=float(env("PRESENCE_DEPART_AFTER", "600")),
        stale_after=float(env("PRESENCE_STALE_AFTER", "900")),
        retention_days=float(env("PRESENCE_RETENTION_DAYS", "30")),
    )
    service = Service(
        feed_dir=Path(env("PRESENCE_FEED_DIR", "/feed")),
        data_dir=Path(env("PRESENCE_DATA_DIR", "data")),
        ignore_file=Path(env("PRESENCE_IGNORE_FILE", "ignorelist.config")),
        settings=settings,
        out_dir=Path(out) if (out := env("PRESENCE_OUT_DIR")) else None,
    )
    service.poll_once()
    threading.Thread(target=service.run, name="poller", daemon=True).start()
    serve(create_app(service), host="0.0.0.0", port=int(env("PRESENCE_PORT", "5001")), threads=4)


if __name__ == "__main__":
    main()
