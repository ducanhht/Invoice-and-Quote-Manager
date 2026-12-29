from decimal import Decimal

from django.core.exceptions import ValidationError


def validate_quantity(value: Decimal) -> None:
    if value <= 0:
        raise ValidationError("Số lượng phải lớn hơn 0.")
    if value != value.to_integral_value():
        raise ValidationError("Số lượng phải là số nguyên.")
    if value > 9_999_999_999:
        raise ValidationError("Số lượng vượt quá giới hạn cho phép.")
