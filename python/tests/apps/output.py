"""Writes in every way there is. What it prints must be the same with and without the package."""

import logging
import logging.config
import sys
import traceback

from loguru import logger

logging.getLogger("a").info("the level is still WARNING, so this is hidden")
logging.basicConfig(level=logging.INFO, format="%(name)s %(levelname)s %(message)s")
logging.getLogger("a").info("first %s", 1)
logging.config.dictConfig(
    {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"f": {"format": "%(message)s"}},
        "handlers": {"h": {"class": "logging.StreamHandler", "formatter": "f"}},
        "loggers": {"alone": {"handlers": ["h"], "propagate": False, "level": "INFO"}},
    }
)
logging.getLogger("alone").info("does not reach the root")
try:
    {}["sku"]
except KeyError:
    logging.getLogger("a").exception("no such item")
    traceback.print_exc()
logger.remove()
logger.add(sys.stdout, level="WARNING", format="{level} {message}")
logger.info("loguru hidden")
logger.bind(order_id=9).warning("loguru shown")
try:
    int("x")
except ValueError:
    logger.exception("loguru error")
print("half a line, ", end="")
print("and the rest")
print("to stderr", file=sys.stderr)
print('{"level": "error", "event": "json line"}')
print("\x1b[31mred\x1b[0m", "text", sep="-")
print()


class Both(logging.Handler):
    def emit(self, record):
        logger.warning(record.getMessage())


bridged = logging.getLogger("bridged")
bridged.propagate = False
bridged.addHandler(Both())
bridged.warning("through both")
