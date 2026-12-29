"""
Cấu hình Django cho dự án Invoice & Quote Manager.
Sử dụng SQLite cho môi trường Local, sẵn sàng chuyển sang PostgreSQL qua biến môi trường.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

def env_flag(name, default=False):
    return os.environ.get(name, str(default)).lower() in ("true", "1", "yes")


PRODUCTION = os.environ.get("DJANGO_ENV", "local") == "production"
DEBUG = not PRODUCTION and env_flag("DJANGO_DEBUG", True)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "" if PRODUCTION else "127.0.0.1,localhost").split(",")
    if host.strip()
]
if PRODUCTION and (len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5 or SECRET_KEY.startswith("django-insecure-")):
    raise ImproperlyConfigured("Hãy đặt DJANGO_SECRET_KEY ngẫu nhiên với ít nhất 50 ký tự.")
if PRODUCTION and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Hãy khai báo tên miền cụ thể trong DJANGO_ALLOWED_HOSTS.")
if not SECRET_KEY:
    SECRET_KEY = "django-insecure-local-dev-key-change-in-production-invoice-quote-mgr"

SECURE_SSL_REDIRECT = PRODUCTION
SESSION_COOKIE_SECURE = PRODUCTION
CSRF_COOKIE_SECURE = PRODUCTION
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "3600")) if PRODUCTION else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = PRODUCTION and env_flag("DJANGO_HSTS_INCLUDE_SUBDOMAINS")
SECURE_HSTS_PRELOAD = PRODUCTION and env_flag("DJANGO_HSTS_PRELOAD")
if PRODUCTION and env_flag("DJANGO_TRUST_PROXY_HTTPS"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Thư viện bên thứ ba
    "django_filters",
    # Apps nội bộ
    "catalog.apps.CatalogConfig",
    "billing.apps.BillingConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "config.backups.SQLiteBackupMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.access.SQLiteBusyResponse",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database: Mặc định SQLite cho Local. Sẵn sàng chuyển sang PostgreSQL khi thiết lập DB_ENGINE=postgresql
if os.environ.get("DB_ENGINE") == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME", "invoice_quote_manager"),
            "USER": os.environ.get("DB_USER", "postgres"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "localhost"),
            "PORT": os.environ.get("DB_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("DB_SQLITE_PATH") or BASE_DIR / "db.sqlite3",
            "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 20},
        }
    }

# Bốn trường mỗi dòng, thêm khoảng trống cho thông tin chung và báo lỗi quá giới hạn.
DOCUMENT_MAX_ROWS = 500
DATA_UPLOAD_MAX_NUMBER_FIELDS = 4 * DOCUMENT_MAX_ROWS + 100

SQLITE_AUTO_BACKUP = env_flag("SQLITE_AUTO_BACKUP", True)
SQLITE_BACKUP_DIR = os.environ.get("SQLITE_BACKUP_DIR")

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# Ngôn ngữ và múi giờ chuẩn Việt Nam
LANGUAGE_CODE = "vi"
TIME_ZONE = "Asia/Ho_Chi_Minh"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Thông tin đơn vị bán hàng mặc định (dùng cho mẫu in PDF Báo giá / Hóa đơn)
COMPANY_INFO = {
    "name": "CÔNG TY TNHH GIẢI PHÁP PHẦN MỀM ĐỨC ANH",
    "tax_code": "0316892451",
    "address": "Tầng 8, Tòa nhà VietAn Tower, 128 Nguyễn Thị Minh Khai, Quận 3, TP. Hồ Chí Minh",
    "phone": "0123456789",
    "email": "ketoan@vietansoft.vn",
    "bank_account": "1234 5678 9987 65 - Techcombank CN TP. Hồ Chí Minh",
}
