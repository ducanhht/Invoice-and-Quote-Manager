import sqlite3

from django.core.management.base import BaseCommand, CommandError

from config.backups import backup_sqlite


class Command(BaseCommand):
    help = "Sao lưu và kiểm tra toàn vẹn cơ sở dữ liệu SQLite đang sử dụng."

    def handle(self, *args, **options):
        try:
            path = backup_sqlite()
        except (OSError, ValueError, sqlite3.Error) as exc:
            raise CommandError(f"Không thể sao lưu SQLite. {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"Đã kiểm tra bản sao {path}"))
