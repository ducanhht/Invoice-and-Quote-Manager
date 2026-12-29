import sqlite3

from django.contrib.auth.decorators import login_required, permission_required
from django.db import OperationalError, connection
from django.http import HttpResponse


def require_permissions(view, *permissions):
    return login_required(permission_required(permissions, raise_exception=True)(view))


class SQLiteBusyResponse:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if connection.vendor != "sqlite" or not isinstance(exception, OperationalError):
            return None
        sqlite_error = getattr(exception.__cause__, "sqlite_errorcode", 0) & 0xFF
        if sqlite_error in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return HttpResponse(
                "Cơ sở dữ liệu đang bận. Vui lòng thử lại sau ít phút.",
                status=503,
                headers={"Retry-After": "2"},
            )
