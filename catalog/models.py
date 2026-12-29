from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Trim, Upper

from catalog.fields import VNDField


TAX_RATE_CHOICES = [
    (Decimal("0.00"), "0%"),
    (Decimal("5.00"), "5%"),
    (Decimal("8.00"), "8%"),
    (Decimal("10.00"), "10%"),
]

ALLOWED_TAX_RATES = frozenset(rate for rate, _ in TAX_RATE_CHOICES)


class Customer(models.Model):
    """Danh mục Khách hàng (Doanh nghiệp hoặc Cá nhân)."""

    code = models.CharField(
        "Mã khách hàng",
        max_length=32,
        unique=True,
        help_text="Ví dụ: KH-0001",
    )
    name = models.CharField("Tên khách hàng / Công ty", max_length=255)
    tax_code = models.CharField(
        "Mã số thuế",
        max_length=32,
        blank=True,
        default="",
        help_text="Mã số thuế doanh nghiệp hoặc cá nhân (10 hoặc 13 chữ số)",
    )
    address = models.TextField("Địa chỉ", blank=True, default="")
    phone = models.CharField("Số điện thoại", max_length=32, blank=True, default="")
    email = models.EmailField("Email", blank=True, default="")
    is_active = models.BooleanField("Đang hoạt động", default=True)
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("Ngày cập nhật", auto_now=True)

    class Meta:
        ordering = ["-created_at", "code"]
        verbose_name = "Khách hàng"
        verbose_name_plural = "Khách hàng"
        constraints = [
            models.UniqueConstraint(Upper(Trim("code")), name="uniq_customer_code_normalized"),
        ]
        indexes = [
            models.Index(fields=["code"], name="idx_customer_code"),
            models.Index(fields=["name"], name="idx_customer_name"),
            models.Index(fields=["tax_code"], name="idx_customer_tax_code"),
            models.Index(fields=["is_active"], name="idx_customer_active"),
        ]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"

    @property
    def has_related_documents(self) -> bool:
        """Kiểm tra khách hàng đã phát sinh Báo giá hoặc Hóa đơn hay chưa."""
        return self.quotes.exists() or self.invoices.exists()


class Product(models.Model):
    """Danh mục Sản phẩm / Dịch vụ."""

    sku = models.CharField(
        "Mã SKU",
        max_length=64,
        unique=True,
        help_text="Mã định danh duy nhất của sản phẩm/dịch vụ (VD: SP-001)",
    )
    name = models.CharField("Tên sản phẩm / Dịch vụ", max_length=255)
    unit = models.CharField("Đơn vị tính", max_length=50, default="Cái")
    unit_price = VNDField(
        "Đơn giá niêm yết (VNĐ)",
        max_digits=18,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Đơn giá đã bao gồm thuế, làm tròn đến đồng VNĐ",
    )
    default_tax_rate = models.DecimalField(
        "Thuế suất nội bộ (%)",
        max_digits=5,
        decimal_places=2,
        choices=TAX_RATE_CHOICES,
        default=Decimal("10.00"),
    )
    default_discount_percent = models.DecimalField(
        "Chiết khấu mặc định (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
        help_text="Chiết khấu (%) mặc định tự điền khi lập báo giá hoặc phiếu bán hàng",
    )
    description = models.TextField("Mô tả", blank=True, default="")
    is_active = models.BooleanField("Đang kinh doanh", default=True)
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("Ngày cập nhật", auto_now=True)

    class Meta:
        ordering = ["sku", "name"]
        verbose_name = "Sản phẩm / Dịch vụ"
        verbose_name_plural = "Sản phẩm / Dịch vụ"
        indexes = [
            models.Index(fields=["sku"], name="idx_product_sku"),
            models.Index(fields=["name"], name="idx_product_name"),
            models.Index(fields=["is_active"], name="idx_product_active"),
        ]
        constraints = [
            models.UniqueConstraint(Upper(Trim("sku")), name="uniq_product_sku_normalized"),
            models.CheckConstraint(
                condition=Q(unit_price__gte=Decimal("0")),
                name="chk_product_unit_price_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(
                    default_tax_rate__in=[
                        Decimal("0.00"),
                        Decimal("5.00"),
                        Decimal("8.00"),
                        Decimal("10.00"),
                    ]
                ),
                name="chk_product_default_tax_rate_valid",
            ),
            models.CheckConstraint(
                condition=Q(default_discount_percent__gte=Decimal("0.00"))
                & Q(default_discount_percent__lte=Decimal("100.00")),
                name="chk_product_default_discount_0_100",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.sku} - {self.name}"

    @property
    def has_related_documents(self) -> bool:
        """Kiểm tra sản phẩm đã xuất hiện trong Báo giá hoặc Hóa đơn hay chưa."""
        return self.quote_items.exists() or self.invoice_items.exists()
