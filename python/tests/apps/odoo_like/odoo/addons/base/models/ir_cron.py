"""The parts of Odoo's ir_cron.py that a job passes. OLD: as in Odoo 17, where a failed job ends quietly."""

import logging
import os
import sqlite3
from types import SimpleNamespace

_logger = logging.getLogger(__name__)
OLD = os.environ.get("ODOO") == "17"


def query(text):
    return sqlite3.connect(":memory:").cursor().execute(text).fetchall()


class ir_cron:
    _name = "ir.cron"
    env = SimpleNamespace(cr=SimpleNamespace(dbname="shop"))

    @classmethod
    def _process_jobs(cls, db_name):
        query("select 'any work?'")
        for name in ("Daily orders", "Broken job"):
            try:
                cls()._callback(name, 7, *([1] if OLD else []))
            except KeyError:
                pass

    def _callback(self, cron_name, server_action_id, job_id=None):
        try:
            query("select 'the job'")
            if cron_name == "Broken job":
                raise KeyError("summary_settings")
            _logger.info("Job %r done", cron_name)
        except Exception as e:
            _logger.exception("Job %r failed", cron_name)
            if not OLD:
                raise
            self._handle_callback_exception(cron_name, server_action_id, job_id, e)

    if os.environ.get("ODOO") == "20":

        @staticmethod
        def _process_jobs(db_name, look=_process_jobs.__func__):
            look(ir_cron, db_name)

    if OLD:

        def _handle_callback_exception(self, cron_name, server_action_id, job_id, job_exception):
            pass
