"""What every web app here does for an order: a query, and a line in each way an app writes one."""

import logging
import sqlite3

from loguru import logger

log = logging.getLogger("shop")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def order(number):
    db = sqlite3.connect(":memory:")
    db.cursor().execute("select 1").fetchall()
    log.info("order %s", number, extra={"order_id": number})
    log.warning("slow stock")
    log.debug("hidden line")
    logger.info("loguru line")
    print("print line", number)
    if number == 13:
        raise ValueError("bad stock")
    return {"id": number}
