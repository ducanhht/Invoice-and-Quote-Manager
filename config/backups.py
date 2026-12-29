"""Bản sao SQLite nhất quán, chỉ công bố sau khi kiểm tra."""

import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.conf import settings
from django.contrib import messages
from django.db import connection
from django.db.backends.sqlite3._functions import register
from django.utils import timezone

logger = logging.getLogger(__name__)


def sqlite_path():
    name = str(connection.settings_dict["NAME"])
    if connection.vendor != "sqlite" or name == ":memory:" or name.startswith("file:"):
        return None
    return Path(name).resolve()


def backup_sqlite(*, automatic=False):
    source = sqlite_path()
    if not source or not source.is_file():
        raise ValueError("Cần một tệp SQLite hiện có để sao lưu.")
    folder = Path(settings.SQLITE_BACKUP_DIR or source.parent / "backups")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Khóa riêng giữa các tiến trình sao lưu, không khóa ghi cơ sở dữ liệu bán hàng.
    with closing(sqlite3.connect(folder / ".backup.lock", timeout=30)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        now = timezone.localtime()
        label = now.strftime("auto-%Y%m%d" if automatic else "manual-%Y%m%d-%H%M%S-%f")
        target = folder / f"{source.name}-{label}.sqlite3"
        if target.resolve() == source or (not automatic and target.exists()):
            raise ValueError("Đường dẫn bản sao đã được sử dụng.")
        with NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as handle:
            temp = Path(handle.name)
        try:
            with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
                with closing(sqlite3.connect(temp)) as dest:
                    src.backup(dest)
                    register(dest)  # Chỉ mục năm phát hành dùng hàm ngày tháng của Django.
                    if dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                        raise ValueError("Bản sao không đạt kiểm tra toàn vẹn.")
                    if dest.execute("PRAGMA foreign_key_check").fetchone():
                        raise ValueError("Bản sao có lỗi khóa ngoại.")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    return target


class SQLiteBackupMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (request.method == "POST" and response.status_code in (302, 303)
                and request.resolver_match and request.resolver_match.namespace in ("billing", "catalog", "admin")
                and settings.SQLITE_AUTO_BACKUP and sqlite_path()):
            try:
                backup_sqlite(automatic=True)
            except (OSError, ValueError, sqlite3.Error):
                logger.exception("Không tạo được bản sao SQLite tự động")
                messages.warning(request, "Sao lưu tự động thất bại. Kiểm tra thư mục sao lưu và dung lượng đĩa.")
        return response
