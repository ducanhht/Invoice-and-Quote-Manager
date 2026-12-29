from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models


MAX_VND = 999_999_999_999_999_999


class VNDField(models.DecimalField):
    """Use Decimal in Python and store whole đồng in a signed 64-bit column."""

    def get_internal_type(self):
        return "BigIntegerField"

    def get_prep_value(self, value):
        if isinstance(value, float):
            raise ValidationError("Số tiền phải được nhập chính xác theo đơn vị đồng.")
        value = super().get_prep_value(value)
        if value is None:
            return None
        if value != value.to_integral_value() or abs(value) > MAX_VND:
            raise ValidationError("Số tiền VNĐ phải là số nguyên có tối đa 18 chữ số.")
        return int(value)

    def get_db_prep_value(self, value, connection, prepared=False):
        return value if prepared else self.get_prep_value(value)

    def from_db_value(self, value, expression, connection):
        return Decimal(value) if value is not None else None
