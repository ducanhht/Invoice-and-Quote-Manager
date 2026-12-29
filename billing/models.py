from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import ExtractYear
from django.utils import timezone

from billing.validators import validate_quantity
from catalog.fields import VNDField
from catalog.models import TAX_RATE_CHOICES


MAX_INVOICE_NUMBER = 99_999_999


class PaymentMethod(models.TextChoices):
    CASH = "CASH", "Tiền mặt"
    BANK_TRANSFER = "BANK_TRANSFER", "Chuyển khoản"


class DocumentSequence(models.Model):
    """
    Bảng bộ đếm sinh mã chứng từ an toàn đồng thời (Concurrency-safe).
    Kết hợp @transaction.atomic + select_for_update() trong billing/services.py
    để cấp số theo năm cho báo giá, phiếu bán hàng và theo ngày cho phiếu thu.
    """

    class DocType(models.TextChoices):
        QUOTE = "BG", "Báo giá"
        INVOICE = "HD", "Phiếu bán hàng"
        INVOICE_NUMBER = "HD-NUM", "Số thứ tự phát hành"
        RECEIPT = "PT", "Phiếu thu"

    doc_type = models.CharField("Loại chứng từ", max_length=10, choices=DocType.choices)
    period_yyyymm = models.CharField("Kỳ phát hành", max_length=8)
    last_number = models.PositiveIntegerField("Số thứ tự gần nhất", default=0)

    class Meta:
        verbose_name = "Bộ đếm mã chứng từ"
        verbose_name_plural = "Bộ đếm mã chứng từ"
        constraints = [
            models.UniqueConstraint(
                fields=["doc_type", "period_yyyymm"],
                name="uniq_document_sequence_doc_type_period",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.doc_type}-{self.period_yyyymm} (#{self.last_number:04d})"


class InternalDocument(models.Model):
    created_by_name = models.CharField("Người lập", max_length=320, blank=True, default="")
    discount_percent = models.DecimalField(
        "Chiết khấu (%)", max_digits=5, decimal_places=2, null=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )
    # Chỉ lưu mức chung khi các dòng cùng thuế suất nội bộ.
    tax_rate = models.DecimalField(
        "Thuế suất (%)", max_digits=5, decimal_places=2, choices=TAX_RATE_CHOICES, null=True,
    )

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=Q(discount_percent__range=(0, 100)) & Q(tax_rate__in=[r for r, _ in TAX_RATE_CHOICES]),
                name="chk_%(class)s_rates",
            ),
        ]


class Quote(InternalDocument):
    """Chứng từ Báo giá (Quote) với snapshot khách hàng tại thời điểm lập."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Bản nháp"
        SENT = "SENT", "Đã gửi"
        CONVERTED = "CONVERTED", "Đã lập phiếu"
        CANCELLED = "CANCELLED", "Đã hủy"

    code = models.CharField("Số báo giá", max_length=32, unique=True)
    customer = models.ForeignKey(
        "catalog.Customer",
        on_delete=models.PROTECT,
        related_name="quotes",
        verbose_name="Khách hàng",
    )

    # Snapshot thông tin khách hàng tại thời điểm lập báo giá
    customer_name_snapshot = models.CharField("Tên khách hàng (Snapshot)", max_length=255)
    customer_tax_code_snapshot = models.CharField(
        "Mã số thuế (Snapshot)", max_length=32, blank=True, default=""
    )
    customer_address_snapshot = models.TextField(
        "Địa chỉ (Snapshot)", blank=True, default=""
    )

    customer_phone_snapshot = models.CharField("Điện thoại khách hàng", max_length=32, blank=True)

    issue_date = models.DateField("Ngày lập", default=timezone.localdate)
    valid_until = models.DateField("Hiệu lực đến ngày", null=True, blank=True)
    status = models.CharField(
        "Trạng thái",
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    notes = models.TextField("Ghi chú", blank=True, default="")

    # Tổng tiền chứng từ (chỉ tính tự động qua billing/services.py, tuyệt đối không dùng float)
    subtotal = VNDField(
        "Tổng tiền hàng (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    discount_amount = VNDField(
        "Tổng chiết khấu (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    net_amount = VNDField(
        "Tiền trước thuế (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    tax_amount = VNDField(
        "Tổng thuế GTGT (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    total_amount = VNDField(
        "Tổng thanh toán (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )

    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("Ngày cập nhật", auto_now=True)

    class Meta:
        ordering = ["-issue_date", "-created_at"]
        verbose_name = "Báo giá"
        verbose_name_plural = "Báo giá"
        indexes = [
            models.Index(fields=["code"], name="idx_quote_code"),
            models.Index(fields=["status"], name="idx_quote_status"),
            models.Index(fields=["issue_date"], name="idx_quote_issue_date"),
        ]
        constraints = InternalDocument.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(subtotal__gte=Decimal("0"))
                & Q(discount_amount__gte=Decimal("0"))
                & Q(net_amount__gte=Decimal("0"))
                & Q(tax_amount__gte=Decimal("0"))
                & Q(total_amount__gte=Decimal("0")),
                name="chk_quote_totals_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} - {self.customer_name_snapshot}"


class QuoteItem(models.Model):
    """Dòng hàng chi tiết của Báo giá (có snapshot sản phẩm & giá tại thời điểm lập)."""

    quote = models.ForeignKey(
        Quote,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Báo giá",
    )
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.PROTECT,
        related_name="quote_items",
        verbose_name="Sản phẩm",
    )
    line_order = models.PositiveIntegerField("Thứ tự dòng", default=1)

    # Snapshot thông tin sản phẩm
    product_name_snapshot = models.CharField("Tên hàng hóa/dịch vụ (Snapshot)", max_length=255)
    sku_snapshot = models.CharField("SKU đã lưu", max_length=64, blank=True, editable=False)
    sku_at_upgrade = models.BooleanField("SKU ghi nhận khi nâng cấp", default=False, editable=False)
    unit_snapshot = models.CharField("Đơn vị tính (Snapshot)", max_length=50)

    # Tham số dòng hàng (cho phép chỉnh sửa khi báo giá còn ở DRAFT)
    quantity = models.DecimalField(
        "Số lượng",
        max_digits=12,
        decimal_places=2,
        validators=[validate_quantity],
    )
    unit_price = VNDField(
        "Đơn giá (VNĐ)",
        max_digits=18,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("0"))],
    )
    discount_percent = models.DecimalField(
        "Chiết khấu (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
    )
    tax_rate = models.DecimalField(
        "Thuế suất GTGT (%)",
        max_digits=5,
        decimal_places=2,
        choices=TAX_RATE_CHOICES,
        default=Decimal("10.00"),
    )

    # Thành tiền dòng hàng (tính bằng ROUND_HALF_UP thành số nguyên VNĐ)
    line_subtotal = VNDField(
        "Thành tiền chưa CK (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    line_discount = VNDField(
        "Tiền chiết khấu (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    line_net = VNDField(
        "Tiền trước thuế (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    line_tax = VNDField(
        "Tiền thuế GTGT (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    line_total = VNDField(
        "Tổng dòng (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )

    class Meta:
        ordering = ["line_order", "id"]
        verbose_name = "Dòng hàng báo giá"
        verbose_name_plural = "Dòng hàng báo giá"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0")),
                name="chk_quote_item_quantity_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=Decimal("0")),
                name="chk_quote_item_unit_price_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(discount_percent__gte=Decimal("0.00"))
                & Q(discount_percent__lte=Decimal("100.00")),
                name="chk_quote_item_discount_0_100",
            ),
            models.CheckConstraint(
                condition=Q(
                    tax_rate__in=[
                        Decimal("0.00"),
                        Decimal("5.00"),
                        Decimal("8.00"),
                        Decimal("10.00"),
                    ]
                ),
                name="chk_quote_item_tax_rate_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quote.code} - {self.product_name_snapshot}"


class Invoice(InternalDocument):
    """Chứng từ Phiếu bán hàng (Invoice) với quản lý công nợ và lưu liên kết tới báo giá nguồn."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Bản nháp"
        UNPAID = "UNPAID", "Chưa thanh toán"
        PARTIAL = "PARTIAL", "Thanh toán một phần"
        PAID = "PAID", "Đã thanh toán"
        CANCELLED = "CANCELLED", "Đã hủy"

    code = models.CharField("Mã chứng từ", max_length=32, unique=True)
    internal_number = models.PositiveIntegerField(
        "Số thứ tự phát hành", null=True, blank=True, editable=False,
    )
    cancellation_reason = models.TextField("Lý do hủy", blank=True, default="")
    source_quote = models.ForeignKey(
        Quote,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="sales_documents",
        verbose_name="Báo giá nguồn",
    )
    customer = models.ForeignKey(
        "catalog.Customer",
        on_delete=models.PROTECT,
        related_name="invoices",
        verbose_name="Khách hàng",
    )

    # Snapshot thông tin khách hàng tại thời điểm lập phiếu bán hàng
    customer_name_snapshot = models.CharField("Tên khách hàng (Snapshot)", max_length=255)
    customer_tax_code_snapshot = models.CharField(
        "Mã số thuế (Snapshot)", max_length=32, blank=True, default=""
    )
    customer_address_snapshot = models.TextField(
        "Địa chỉ (Snapshot)", blank=True, default=""
    )

    customer_phone_snapshot = models.CharField("Điện thoại khách hàng", max_length=32, blank=True)


    issue_date = models.DateField("Ngày lập", default=timezone.localdate)
    due_date = models.DateField("Hạn thanh toán", null=True, blank=True)
    agreed_payment_method = models.CharField(
        "Hình thức thanh toán thỏa thuận", max_length=20, choices=PaymentMethod.choices,
        blank=True, default="",
    )
    issued_at = models.DateTimeField("Thời điểm phát hành", null=True, blank=True)
    status = models.CharField(
        "Trạng thái",
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    notes = models.TextField("Ghi chú", blank=True, default="")

    # Tổng tiền & Công nợ (tất cả tính tự động qua billing/services.py)
    subtotal = VNDField(
        "Tổng tiền hàng (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    discount_amount = VNDField(
        "Tổng chiết khấu (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    net_amount = VNDField(
        "Tiền trước thuế (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    tax_amount = VNDField(
        "Tổng thuế GTGT (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    total_amount = VNDField(
        "Tổng thanh toán (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    amount_paid = VNDField(
        "Đã thanh toán (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    amount_due = VNDField(
        "Còn nợ phải thu (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )

    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("Ngày cập nhật", auto_now=True)

    class Meta:
        ordering = ["-issue_date", "-created_at"]
        verbose_name = "Phiếu bán hàng"
        verbose_name_plural = "Phiếu bán hàng"
        indexes = [
            models.Index(fields=["code"], name="idx_invoice_code"),
            models.Index(fields=["status"], name="idx_invoice_status"),
            models.Index(fields=["issue_date"], name="idx_invoice_issue_date"),
            models.Index(fields=["due_date"], name="idx_invoice_due_date"),
        ]
        constraints = InternalDocument.Meta.constraints + [
            models.UniqueConstraint(
                fields=["source_quote"], condition=~Q(status="CANCELLED"),
                name="uniq_active_invoice_for_quote",
            ),
            models.UniqueConstraint(
                ExtractYear("issue_date"), "internal_number",
                name="uniq_invoice_internal_number_year",
            ),
            models.CheckConstraint(
                condition=Q(internal_number__isnull=True)
                | Q(internal_number__gte=1, internal_number__lte=MAX_INVOICE_NUMBER),
                name="chk_invoice_internal_number_range",
            ),
            models.CheckConstraint(
                condition=Q(subtotal__gte=Decimal("0"))
                & Q(discount_amount__gte=Decimal("0"))
                & Q(net_amount__gte=Decimal("0"))
                & Q(tax_amount__gte=Decimal("0"))
                & Q(total_amount__gte=Decimal("0"))
                & Q(amount_paid__gte=Decimal("0"))
                & Q(amount_due__gte=Decimal("0")),
                name="chk_invoice_amounts_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} - {self.customer_name_snapshot}"

    @property
    def is_overdue(self) -> bool:
        """Kiểm tra phiếu bán hàng đã quá hạn thanh toán chưa."""
        if self.status not in (self.Status.UNPAID, self.Status.PARTIAL):
            return False
        if not self.due_date:
            return False
        return self.due_date < timezone.localdate()


class InvoiceItem(models.Model):
    """Dòng hàng chi tiết của Phiếu bán hàng (khóa cứng sau khi phiếu bán hàng phát hành)."""

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Phiếu bán hàng",
    )
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.PROTECT,
        related_name="invoice_items",
        verbose_name="Sản phẩm",
    )
    line_order = models.PositiveIntegerField("Thứ tự dòng", default=1)

    # Snapshot thông tin sản phẩm
    product_name_snapshot = models.CharField("Tên hàng hóa/dịch vụ (Snapshot)", max_length=255)
    sku_snapshot = models.CharField("SKU đã lưu", max_length=64, blank=True, editable=False)
    sku_at_upgrade = models.BooleanField("SKU ghi nhận khi nâng cấp", default=False, editable=False)
    unit_snapshot = models.CharField("Đơn vị tính (Snapshot)", max_length=50)

    quantity = models.DecimalField(
        "Số lượng",
        max_digits=12,
        decimal_places=2,
        validators=[validate_quantity],
    )
    unit_price = VNDField(
        "Đơn giá (VNĐ)",
        max_digits=18,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("0"))],
    )
    discount_percent = models.DecimalField(
        "Chiết khấu (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
    )
    tax_rate = models.DecimalField(
        "Thuế suất GTGT (%)",
        max_digits=5,
        decimal_places=2,
        choices=TAX_RATE_CHOICES,
        default=Decimal("10.00"),
    )

    line_subtotal = VNDField(
        "Thành tiền chưa CK (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    line_discount = VNDField(
        "Tiền chiết khấu (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    line_net = VNDField(
        "Tiền trước thuế (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    line_tax = VNDField(
        "Tiền thuế GTGT (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )
    line_total = VNDField(
        "Tổng dòng (VNĐ)",
        max_digits=18,
        decimal_places=0,
        default=Decimal("0"),
    )

    class Meta:
        ordering = ["line_order", "id"]
        verbose_name = "Dòng hàng phiếu bán hàng"
        verbose_name_plural = "Dòng hàng phiếu bán hàng"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0")),
                name="chk_invoice_item_quantity_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=Decimal("0")),
                name="chk_invoice_item_unit_price_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(discount_percent__gte=Decimal("0.00"))
                & Q(discount_percent__lte=Decimal("100.00")),
                name="chk_invoice_item_discount_0_100",
            ),
            models.CheckConstraint(
                condition=Q(
                    tax_rate__in=[
                        Decimal("0.00"),
                        Decimal("5.00"),
                        Decimal("8.00"),
                        Decimal("10.00"),
                    ]
                ),
                name="chk_invoice_item_tax_rate_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.invoice.code} - {self.product_name_snapshot}"


class Payment(models.Model):
    """Phiếu thu / Đợt thanh toán gắn với một Phiếu bán hàng."""

    Method = PaymentMethod

    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="payments",
        verbose_name="Phiếu bán hàng",
    )
    collected_by_name = models.CharField("Người thu", max_length=320, blank=True, default="")
    request_id = models.UUIDField(null=True, blank=True, editable=False)
    payment_date = models.DateField("Ngày thanh toán", default=timezone.localdate)
    amount = VNDField(
        "Số tiền thanh toán (VNĐ)",
        max_digits=18,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("1"))],
    )
    method = models.CharField(
        "Phương thức thanh toán",
        max_length=20,
        choices=Method.choices,
        default=Method.BANK_TRANSFER,
    )
    receipt_number = models.CharField("Số phiếu thu", max_length=32, unique=True, editable=False)
    bank_transaction_code = models.CharField("Mã giao dịch ngân hàng", max_length=64, blank=True, default="")
    notes = models.TextField("Ghi chú", blank=True, default="")
    created_at = models.DateTimeField("Ngày ghi nhận", auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-created_at"]
        verbose_name = "Phiếu thu / Thanh toán"
        verbose_name_plural = "Phiếu thu / Thanh toán"
        indexes = [
            models.Index(fields=["payment_date"], name="idx_payment_date"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "request_id"], name="uq_payment_invoice_request"),
            models.CheckConstraint(condition=~Q(receipt_number=""), name="chk_payment_receipt_number"),
            models.CheckConstraint(
                condition=Q(method=PaymentMethod.BANK_TRANSFER) | Q(bank_transaction_code=""),
                name="chk_payment_bank_transfer_code",
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0")),
                name="chk_payment_amount_gt_0",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.receipt_number} - {self.invoice.code} - {self.amount} VNĐ ({self.payment_date})"
