from pathlib import Path

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def versioned_static(path):
    """Đổi URL khi tệp giao diện thay đổi, giữ bộ nhớ đệm giữa các lần mở trang."""
    url = static(path)
    source = finders.find(path)
    if not source:
        return url
    version = Path(source).stat().st_mtime_ns
    return f"{url}?v={version}"
