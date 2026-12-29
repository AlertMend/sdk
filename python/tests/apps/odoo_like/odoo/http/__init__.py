"""One file with everything until Odoo 19, a package with a file for each part since 20."""

# ruff: noqa: F401
import os

if os.environ.get("ODOO") == "20":
    from . import dispatcher, router, session
else:
    from .._web import Application, HTTPException, Request, SessionExpiredException, _dispatchers, root
