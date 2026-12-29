# ruff: noqa: F401
from .._web import Application, Request, root

# No longer a method of the request.
_set_request_dispatcher = Request._set_request_dispatcher
del Request._set_request_dispatcher
