from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django import template

from billing.utils_vn_money import vnd_to_vietnamese_words

register = template.Library()


@register.filter(name="vnd")
def format_vnd(value, suffix: str = " ₫") -> str:
    """
    Định dạng số tiền VNĐ bằng Decimal chuẩn (không qua float).
    Ví dụ: Decimal('18000000') -> '18.000.000 ₫'
    """
    if value is None or value == "":
        return f"0{suffix}"
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)

    rounded = int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    formatted = f"{rounded:,}".replace(",", ".")
    return f"{formatted}{suffix}"


@register.filter(name="tax_pct")
def format_tax_pct(value) -> str:
    """Hiển thị thuế suất gọn gàng: Decimal('10.00') -> '10%'."""
    if value is None or value == "":
        return "0%"
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    normalized = dec.normalize()
    text = format(normalized, "f")
    return f"{text}%"


@register.filter(name="vn_words")
def format_vn_words(value) -> str:
    """Đọc số tiền VNĐ thành chữ tiếng Việt chuẩn kế toán từ Decimal/int."""
    if value is None or value == "":
        return "Không đồng chẵn"
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return ""
    return vnd_to_vietnamese_words(dec)



@register.filter
def invoice_product_name(value: str) -> str:
    """Đặt thông số cổng kết nối cuối tên hàng trong ngoặc trên phiếu in."""
    if value.endswith(" LAN/USB"):
        return value.removesuffix(" LAN/USB") + " (LAN/USB)"
    return value
