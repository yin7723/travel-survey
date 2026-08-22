import asyncio
import logging

from app.core.config import Settings
from app.core.logging import configure_logging
from app.worker.consumer import run_worker

logger = logging.getLogger(__name__)


def main() -> None:
    settings = Settings(service_name="vote-worker")
    configure_logging(settings.log_level, settings.service_name)
    try:
        asyncio.run(run_worker(settings))
    except KeyboardInterrupt:
        logger.info("Worker interrupted")


if __name__ == "__main__":
    main()
