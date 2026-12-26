"""A whole Django project in one file: `python web_django.py runserver`, or `gunicorn web_django`."""

import os
import sys

from django.conf import settings
from django.core.management import execute_from_command_line
from django.http import JsonResponse
from django.urls import path

DEBUG = True
SECRET_KEY = "test"
ROOT_URLCONF = "web_django"
ALLOWED_HOSTS = ["*"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware"]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}


def read_order(_request, order_id):
    from django.db import connection
    from work import order

    with connection.cursor() as c:
        c.execute("select 2")
    return JsonResponse(order(order_id))


urlpatterns = [path("orders/<int:order_id>", read_order)]
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "web_django")


def application(environ, start_response):
    global _app
    if "_app" not in globals():
        from django.core.wsgi import get_wsgi_application

        _app = get_wsgi_application()
    return _app(environ, start_response)


if __name__ == "__main__":
    assert settings
    execute_from_command_line(sys.argv)
