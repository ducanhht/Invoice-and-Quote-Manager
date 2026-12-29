"""
Module đọc số tiền VNĐ thành chữ tiếng Việt chuẩn kế toán.
Xử lý đúng các trường hợp: mười/mươi, một/mốt, năm/lăm, tư/bốn, linh/lẻ,
số 0 tròn chục, viết hoa chữ cái đầu và kết thúc bằng "đồng chẵn".
"""

from decimal import Decimal, ROUND_HALF_UP

DIGITS = (
    "không",
    "một",
    "hai",
    "ba",
    "bốn",
    "năm",
    "sáu",
    "bảy",
    "tám",
    "chín",
)

GROUP_UNITS = ("", "nghìn", "triệu", "tỷ")


def _read_three_digits(number: int, is_first_group: bool) -> str:
    """Đọc một nhóm 3 chữ số (0..999) theo chuẩn tiếng Việt."""
    hundreds = number // 100
    tens = (number % 100) // 10
    ones = number % 10
    parts: list[str] = []

    if hundreds > 0 or not is_first_group:
        parts.append(f"{DIGITS[hundreds]} trăm")

    if tens == 0:
        if ones > 0:
            if hundreds > 0 or not is_first_group:
                parts.append(f"linh {DIGITS[ones]}")
            else:
                parts.append(DIGITS[ones])
    elif tens == 1:
        parts.append("mười")
        if ones == 1:
            parts.append("một")
        elif ones == 4:
            parts.append("bốn")
        elif ones == 5:
            parts.append("lăm")
        elif ones > 0:
            parts.append(DIGITS[ones])
    else:
        parts.append(f"{DIGITS[tens]} mươi")
        if ones == 1:
            parts.append("mốt")
        elif ones == 4:
            parts.append("tư")
        elif ones == 5:
            parts.append("lăm")
        elif ones > 0:
            parts.append(DIGITS[ones])

    return " ".join(parts)


def vnd_to_vietnamese_words(amount: Decimal | int) -> str:
    """
    Chuyển số tiền VNĐ (Decimal hoặc int) sang chữ tiếng Việt chuẩn hóa đơn.
    Tuyệt đối từ chối kiểu float để đảm bảo chuẩn kế toán.
    """
    if isinstance(amount, float):
        raise TypeError("Không được dùng kiểu float cho tiền tệ. Hãy truyền Decimal hoặc int.")

    if isinstance(amount, Decimal):
        if not amount.is_finite():
            raise ValueError("Số tiền không hợp lệ (không được là NaN hoặc vô cực).")
        rounded = int(amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    elif isinstance(amount, int) and not isinstance(amount, bool):
        rounded = amount
    else:
        raise TypeError(f"Kiểu dữ liệu không hợp lệ cho số tiền: {type(amount).__name__}")

    if rounded == 0:
        return "Không đồng chẵn"

    is_negative = rounded < 0
    value = abs(rounded)

    # Tách thành từng nhóm 3 chữ số từ phải sang trái
    groups: list[int] = []
    while value > 0:
        groups.append(value % 1000)
        value //= 1000

    # Đọc từ trái sang phải (nhóm cao nhất trước)
    words: list[str] = []
    highest_idx = len(groups) - 1
    for idx in range(highest_idx, -1, -1):
        group_val = groups[idx]
        if group_val == 0:
            # Nếu ở vị trí bội số của tỷ và phía trước đã có chữ thì giữ đơn vị "tỷ"
            if idx > 0 and idx % 3 == 0 and words:
                words.append("tỷ")
            continue

        is_first_group = len(words) == 0
        group_text = _read_three_digits(group_val, is_first_group=is_first_group)
        unit_idx = idx % 3
        if idx > 0 and unit_idx == 0:
            unit_text = "tỷ"
        else:
            unit_text = GROUP_UNITS[unit_idx]

        if unit_text:
            words.append(f"{group_text} {unit_text}")
        else:
            words.append(group_text)

    sentence = " ".join(words).strip()
    if is_negative:
        sentence = f"âm {sentence}"

    sentence = sentence[0].upper() + sentence[1:]
    return f"{sentence} đồng chẵn"


def document_amount_in_words(amount: Decimal | int) -> str:
    """Dùng đuôi “đồng” thống nhất trên màn hình và bản in."""
    return vnd_to_vietnamese_words(amount).removesuffix(" chẵn")
