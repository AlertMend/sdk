"""A small stand-in for the parts of Odoo's web layer that a request passes, written for these tests: the same names,
called in the same order. http/ hands them out."""

import json
import logging
import sqlite3
import time

from werkzeug.exceptions import HTTPException, InternalServerError, NotFound
from werkzeug.routing import Map, Rule
from werkzeug.wrappers import Request as HTTPRequest
from werkzeug.wrappers import Response

from .exceptions import UserError

_logger = logging.getLogger(__name__)
_dispatchers = {}


class SessionExpiredException(Exception):
    pass


class Dispatcher:
    def __init_subclass__(cls):
        _dispatchers[cls.routing_type] = cls

    def __init__(self, request):
        self.request = request


class HttpDispatcher(Dispatcher):
    routing_type = "http"

    def dispatch(self, endpoint, args):
        return Response(endpoint(**args))

    def handle_error(self, exc):
        return exc if isinstance(exc, HTTPException) else InternalServerError()


class JsonRPCDispatcher(Dispatcher):
    routing_type = "json"

    def dispatch(self, endpoint, args):
        return self._response(result=endpoint(**self.request.httprequest.get_json()["params"]))

    def handle_error(self, exc):
        return self._response(error={"message": str(exc)})

    def _response(self, **answer):
        return Response(json.dumps(answer), mimetype="application/json")


class SaleOrder:
    _name = "sale.order"

    def web_search_read(self):
        rows = [sqlite3.connect(":memory:").cursor().execute("select 40 + 2").fetchone() for _ in range(3)]
        _logger.info("orders read")
        return rows

    def once_per_row(self):
        cursor = sqlite3.connect(":memory:").cursor()
        for n in range(1150):
            cursor.execute("select abs(?)", [n])
            if n in (5, 1000):  # the same query, but it fails
                try:
                    cursor.execute("select abs(?)", [-(2**63)])
                except sqlite3.OperationalError:
                    pass
            cursor.execute(f"select {n % 3}")

    def stuck(self):
        connection = sqlite3.connect(":memory:")
        connection.create_function("wait", 1, time.sleep)
        connection.cursor().execute("select wait(30)")

    def broken(self):
        raise KeyError("customer_total")

    def refused(self):
        raise UserError("Choose a customer first.")

    def signed_out(self):
        raise SessionExpiredException


def call(model, method, path=None):
    from .api import call_kw

    return call_kw(SaleOrder(), method, [], {})


def screen(subpath=""):
    return "<html>"


def crash():
    raise ValueError("bad page")


ROUTES = Map(
    [
        Rule("/odoo/<path:subpath>", endpoint=(screen, "http")),
        Rule("/crash", endpoint=(crash, "http")),
        Rule("/web/dataset/call_kw/<path:path>", endpoint=(call, "json")),
    ]
)


class Request:
    db = "shop"

    def __init__(self, httprequest):
        self.httprequest = httprequest
        self.dispatcher = _dispatchers["http"](self)

    def _set_request_dispatcher(self, rule):
        self.dispatcher = _dispatchers[rule.endpoint[1]](self)

    def _serve_db(self):
        try:
            rule, args = ROUTES.bind_to_environ(self.httprequest.environ).match(return_rule=True)
        except NotFound:
            if self.httprequest.path == "/about-us":
                return Response("made in the website editor")
            raise
        _choose_dispatcher(self, rule)
        return self.dispatcher.dispatch(rule.endpoint[0], args)


def _choose_dispatcher(request, rule):
    from . import http

    getattr(http, "router", Request)._set_request_dispatcher(request, rule)


class Application:
    def __call__(self, environ, start_response):
        request = Request(HTTPRequest(environ))
        try:
            if "/static/" in request.httprequest.path or environ.get("HTTP_UPGRADE"):
                response = Response("file")
            else:
                response = request._serve_db()
            return response(environ, start_response)
        except Exception as exc:
            if not isinstance(exc, (HTTPException, SessionExpiredException, UserError)):
                _logger.exception("Exception during request handling.")
            return request.dispatcher.handle_error(exc)(environ, start_response)


root = Application()
