"""One worker, as Odoo runs it: the requests in a thread, and the time limit in the main one."""

import logging
import signal
import sys
import threading

import odoo.http
from werkzeug.serving import run_simple


def out_of_time(_signal, _frame):
    raise TimeoutError("CPU time limit exceeded.")


logging.basicConfig(level=logging.INFO)
signal.signal(signal.SIGXCPU, out_of_time)
work = threading.Thread(
    target=run_simple, args=("127.0.0.1", int(sys.argv[1]), getattr(odoo.http, "router", odoo.http).root), daemon=True
)
work.start()
work.join()
