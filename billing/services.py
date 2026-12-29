"""
Tầng Business Logic (Service Layer) cho ứng dụng Invoice & Quote Manager.

Quy tắc bất di bất dịch:
- Tuyệt đối dùng Decimal + ROUND_HALF_UP cho mọi phép tính tài chính.
- Sinh mã chứng từ trong @transaction.atomic + select_for_update().
- Tính chiết khấu trên toàn chứng từ. Thuế đã nằm trong giá bán.
- Toàn bộ nghiệp vụ Báo giá (Sprint 2), Phiếu bán hàng & Thanh toán (Sprint 3) đặt tại đây.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from billing.models import (
    MAX_INVOICE_NUMBER,
    DocumentSequence,
    Invoice,
    InvoiceItem,
    Payment,
    Quote,
    QuoteItem,
)
from billing.validators import validate_quantity
from catalog.fields import MAX_VND
from catalog.models import ALLOWED_TAX_RATES, Customer, Product

VND_QUANTUM = Decimal("1")
HUNDRED = Decimal("100")


def round_vnd(value: Decimal) -> Decimal:
    """Làm tròn số tiền VNĐ theo chuẩn kế toán ROUND_HALF_UP về số nguyên Decimal."""
    if isinstance(value, float):
        raise TypeError("Tuyệt đối không truyền float vào round_vnd().")
    if not isinstance(value, Decimal):
        try:
            value = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValidationError("Giá trị tiền tệ không hợp lệ.") from exc
    if not value.is_finite():
        raise ValidationError("Giá trị tiền tệ không hợp lệ.")
    return value.quantize(VND_QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class LineCalculationResult:
    line_subtotal: Decimal
    line_discount: Decimal
    line_net: Decimal
    line_tax: Decimal
    line_total: Decimal


@dataclass(frozen=True)
class DocumentLineInput:
    """Dữ liệu đầu vào chuẩn hóa cho một dòng hàng Báo giá hoặc Phiếu bán hàng."""

    product: Product
    quantity: Decimal
    unit_price: Decimal
    discount_percent: Decimal = Decimal("0.00")
    tax_rate: Decimal | None = None
    item_id: int | None = None


# Giữ alias để tương thích với các module/test từ Sprint 2
QuoteLineInput = DocumentLineInput


def _validated_subtotal(
    quantity: Decimal, unit_price: Decimal, discount_percent: Decimal, tax_rate: Decimal,
) -> Decimal:
    for field_name, val in (
        ("quantity", quantity),
        ("unit_price", unit_price),
        ("discount_percent", discount_percent),
        ("tax_rate", tax_rate),
    ):
        if isinstance(val, float):
            raise TypeError(f"Trường '{field_name}' không được dùng kiểu float.")
        if not isinstance(val, Decimal) or not val.is_finite():
            raise ValidationError(f"Trường '{field_name}' không hợp lệ.")

    validate_quantity(quantity)
    if unit_price < Decimal("0"):
        raise ValidationError("Đơn giá không được nhỏ hơn 0.")
    if discount_percent < Decimal("0") or discount_percent > HUNDRED:
        raise ValidationError("Tỷ lệ chiết khấu phải nằm trong khoảng 0% đến 100%.")
    if discount_percent != discount_percent.quantize(Decimal("0.01")):
        raise ValidationError("Tỷ lệ chiết khấu tối đa 2 chữ số thập phân.")
    if tax_rate not in ALLOWED_TAX_RATES:
        raise ValidationError("Thuế suất GTGT phải thuộc tập {0%, 5%, 8%, 10%}.")

    if unit_price > MAX_VND:
        raise ValidationError("Đơn giá vượt quá giới hạn 18 chữ số.")
    return round_vnd(quantity * round_vnd(unit_price))


def _included_tax(total: Decimal, rate: Decimal) -> Decimal:
    """Tách phần thuế nội bộ từ giá sau chiết khấu, không cộng vào số phải trả."""
    return round_vnd(total * rate / (HUNDRED + rate))


def _amounts(
    line_subtotal: Decimal, line_discount: Decimal, tax_rate: Decimal,
    previous_at_rate: Decimal = Decimal(0),
) -> LineCalculationResult:
    line_total = line_subtotal - line_discount
    line_tax = _included_tax(previous_at_rate + line_total, tax_rate) - _included_tax(previous_at_rate, tax_rate)

    return LineCalculationResult(
        line_subtotal=line_subtotal,
        line_discount=line_discount,
        line_net=line_total - line_tax,
        line_tax=line_tax,
        line_total=line_total,
    )


def calculate_line_amounts(
    *,
    quantity: Decimal,
    unit_price: Decimal,
    discount_percent: Decimal = Decimal("0.00"),
    tax_rate: Decimal = Decimal("10.00"),
) -> LineCalculationResult:
    """Tính thử khi chứng từ chỉ có một dòng."""
    subtotal = _validated_subtotal(quantity, unit_price, discount_percent, tax_rate)
    return _amounts(subtotal, round_vnd(subtotal * discount_percent / HUNDRED), tax_rate)


def _document_period(value: date) -> str:
    return f"{value.year:04d}"


def _next_document_number(doc_type: str, period: str, *, limit: int | None = None) -> int:
    sequence, _ = DocumentSequence.objects.select_for_update().get_or_create(
        doc_type=doc_type,
        period_yyyymm=period,
    )
    if limit is not None and sequence.last_number >= limit:
        raise ValidationError("Đã hết số phiếu bán hàng nội bộ trong năm lập.")
    sequence.last_number += 1
    sequence.save(update_fields=["last_number"])
    return sequence.last_number


@transaction.atomic
def generate_document_code(doc_type: str, issue_date: date | None = None) -> str:
    """
    Sinh mã chứng từ không trùng theo định dạng BG-YYYY-XXXX hoặc HD-YYYY-XXXX.
    Sử dụng select_for_update() bên trong @transaction.atomic để an toàn đồng thời.
    """
    if doc_type not in (DocumentSequence.DocType.QUOTE, DocumentSequence.DocType.INVOICE):
        raise ValidationError(f"Loại chứng từ không hợp lệ: {doc_type}")

    target_date = issue_date or timezone.localdate()
    period = _document_period(target_date)

    number = _next_document_number(doc_type, period)
    return f"{doc_type}-{period}-{number:04d}"


def _build_document_items_and_totals(
    document: Quote | Invoice,
    item_model: type[QuoteItem] | type[InvoiceItem],
    fk_field: str,
    items_data: Sequence[DocumentLineInput],
    existing_items: Sequence[QuoteItem | InvoiceItem] = (),
    *,
    lock_unit_price: bool = False,
) -> None:
    """Tính chiết khấu bình quân gia quyền theo từng dòng và phân bổ đến từng đồng."""
    if not items_data:
        raise ValidationError("Chứng từ phải có tối thiểu 1 dòng hàng.")
    if len(items_data) > settings.DOCUMENT_MAX_ROWS:
        raise ValidationError(f"Mỗi chứng từ tối đa {settings.DOCUMENT_MAX_ROWS} dòng hàng.")
    subtotal = Decimal(0)
    weighted_discount_sum = Decimal(0)
    totals_by_rate: dict[Decimal, Decimal] = {}

    previous_by_id = {item.pk: item for item in existing_items}
    previous_by_order = {item.line_order: item for item in existing_items}
    used_ids = set()
    prepared_lines = []
    for idx, line in enumerate(items_data, start=1):
        rate = line.product.default_tax_rate if line.tax_rate is None else line.tax_rate
        try:
            line_subtotal = _validated_subtotal(
                quantity=line.quantity,
                unit_price=line.unit_price,
                discount_percent=line.discount_percent,
                tax_rate=rate,
            )
        except ValidationError as exc:
            raise ValidationError([f"Dòng {idx}. {message}" for message in exc.messages]) from exc
        if line_subtotal > MAX_VND:
            raise ValidationError(f"Dòng {idx}. Thành tiền tối đa là 18 chữ số.")
        normalized_price = round_vnd(line.unit_price)

        if line.item_id is None:
            previous = previous_by_order.get(idx)
        else:
            previous = previous_by_id.get(line.item_id)
            if line.item_id and (previous is None or line.item_id in used_ids):
                raise ValidationError(f"Dòng {idx}. Dòng hàng đã thay đổi. Vui lòng tải lại chứng từ.")
        if previous is not None:
            used_ids.add(previous.pk)
        keep_snapshot = previous is not None and previous.product_id == line.product.pk
        if lock_unit_price:
            expected_price = previous.unit_price if keep_snapshot else round_vnd(line.product.unit_price)
            if line.unit_price != expected_price:
                raise ValidationError(f"Dòng {idx}. Đơn giá báo giá là giá niêm yết, không thể thay đổi.")
        if keep_snapshot and line.tax_rate is None:
            rate = previous.tax_rate
        subtotal += line_subtotal
        if subtotal > MAX_VND:
            raise ValidationError("Tổng tiền chứng từ tối đa là 18 chữ số.")
        weighted_discount_sum += line.discount_percent * line_subtotal
        prepared_lines.append(
            {
                "idx": idx,
                "line": line,
                "rate": rate,
                "line_subtotal": line_subtotal,
                "normalized_price": normalized_price,
                "previous": previous,
                "keep_snapshot": keep_snapshot,
            }
        )

    if subtotal > Decimal(0):
        document.discount_percent = (weighted_discount_sum / subtotal).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        discount = round_vnd(subtotal * document.discount_percent / HUNDRED)
    else:
        document.discount_percent = Decimal("0.00")
        discount = Decimal(0)

    line_discounts: list[Decimal] = []
    if discount > Decimal(0) and weighted_discount_sum > Decimal(0):
        cum_weighted = Decimal(0)
        cum_discount = Decimal(0)
        for entry in prepared_lines:
            prior_discount = cum_discount
            cum_weighted += entry["line"].discount_percent * entry["line_subtotal"]
            cum_discount = round_vnd(discount * cum_weighted / weighted_discount_sum)
            line_discounts.append(
                min(entry["line_subtotal"], max(Decimal(0), cum_discount - prior_discount))
            )
    else:
        line_discounts = [Decimal(0)] * len(prepared_lines)

    remaining = discount - sum(line_discounts, Decimal(0))
    if remaining > Decimal(0):
        for i, entry in enumerate(prepared_lines):
            headroom = entry["line_subtotal"] - line_discounts[i]
            if headroom > Decimal(0):
                add = min(headroom, remaining)
                line_discounts[i] += add
                remaining -= add
                if remaining == Decimal(0):
                    break
    elif remaining < Decimal(0):
        excess = -remaining
        for i in range(len(prepared_lines) - 1, -1, -1):
            if line_discounts[i] > Decimal(0):
                take = min(line_discounts[i], excess)
                line_discounts[i] -= take
                excess -= take
                if excess == Decimal(0):
                    break

    rows = []
    for entry, line_discount in zip(prepared_lines, line_discounts):
        line = entry["line"]
        rate = entry["rate"]
        previous = entry["previous"]
        keep_snapshot = entry["keep_snapshot"]
        previous_at_rate = totals_by_rate.get(rate, Decimal(0))
        amounts = _amounts(entry["line_subtotal"], line_discount, rate, previous_at_rate)
        totals_by_rate[rate] = previous_at_rate + amounts.line_total
        rows.append(
            item_model(
                **{fk_field: document},
                product=line.product,
                line_order=entry["idx"],
                product_name_snapshot=previous.product_name_snapshot if keep_snapshot else line.product.name,
                sku_snapshot=previous.sku_snapshot if keep_snapshot else line.product.sku,
                sku_at_upgrade=previous.sku_at_upgrade if keep_snapshot else False,
                unit_snapshot=previous.unit_snapshot if keep_snapshot else line.product.unit,
                quantity=line.quantity,
                unit_price=entry["normalized_price"],
                discount_percent=line.discount_percent,
                tax_rate=rate,
                line_subtotal=entry["line_subtotal"],
                line_discount=amounts.line_discount,
                line_net=amounts.line_net,
                line_tax=amounts.line_tax,
                line_total=amounts.line_total,
            )
        )

    if existing_items:
        document.items.all().delete()
    item_model.objects.bulk_create(rows)

    document.subtotal = subtotal
    document.discount_amount = discount
    document.total_amount = subtotal - discount
    document.tax_rate = rows[0].tax_rate if len(totals_by_rate) == 1 else None
    document.tax_amount = sum(row.line_tax for row in rows)
    document.net_amount = document.total_amount - document.tax_amount
    document.save(
        update_fields=[
            "discount_percent",
            "tax_rate",
            "subtotal",
            "discount_amount",
            "net_amount",
            "tax_amount",
            "total_amount",
            "updated_at",
        ]
    )


# ==============================================================================
# NGHIỆP VỤ BÁO GIÁ (QUOTE SERVICES & STATE MACHINE)
# ==============================================================================

ALLOWED_QUOTE_TRANSITIONS: dict[str, frozenset[str]] = {
    Quote.Status.DRAFT: frozenset({Quote.Status.SENT, Quote.Status.CANCELLED}),
    Quote.Status.SENT: frozenset({Quote.Status.CANCELLED}),
    Quote.Status.CONVERTED: frozenset(),
    Quote.Status.CANCELLED: frozenset(),
}


def _validate_quote_header_and_items(
    *,
    items_data: Sequence[DocumentLineInput],
    issue_date: date,
    valid_until: date | None,
) -> None:
    if not items_data:
        raise ValidationError("Báo giá phải có tối thiểu 1 dòng hàng.")
    if valid_until is not None and valid_until < issue_date:
        raise ValidationError("Ngày hiệu lực không được nhỏ hơn ngày lập báo giá.")


@transaction.atomic
def create_quote(
    *,
    created_by_name: str = "Hệ thống",
    customer: Customer,
    items_data: Sequence[DocumentLineInput],
    issue_date: date | None = None,
    valid_until: date | None = None,
    notes: str = "",
) -> Quote:
    """Tạo Báo giá mới ở trạng thái DRAFT với snapshot khách hàng & dòng hàng."""
    if not customer or not customer.pk:
        raise ValidationError("Vui lòng chọn khách hàng.")
    effective_issue_date = issue_date or timezone.localdate()
    _validate_quote_header_and_items(
        items_data=items_data,
        issue_date=effective_issue_date,
        valid_until=valid_until,
    )

    code = generate_document_code(DocumentSequence.DocType.QUOTE, effective_issue_date)
    quote = Quote.objects.create(
        code=code,
        created_by_name=created_by_name,
        customer=customer,
        customer_name_snapshot=customer.name,
        customer_tax_code_snapshot=customer.tax_code,
        customer_address_snapshot=customer.address,
        customer_phone_snapshot=customer.phone,
        issue_date=effective_issue_date,
        valid_until=valid_until,
        status=Quote.Status.DRAFT,
        notes=(notes or "").strip(),
    )
    _build_document_items_and_totals(
        quote, QuoteItem, "quote", items_data, lock_unit_price=True
    )
    return quote


@transaction.atomic
def update_quote(
    quote: Quote,
    *,
    draft_updated_at: datetime | None = None,
    customer: Customer,
    items_data: Sequence[DocumentLineInput],
    issue_date: date | None = None,
    valid_until: date | None = None,
    notes: str = "",
) -> Quote:
    """Cập nhật Báo giá khi còn ở trạng thái DRAFT."""
    locked_quote = Quote.objects.select_for_update().get(pk=quote.pk)
    if locked_quote.status != Quote.Status.DRAFT:
        raise ValidationError(
            "Chỉ được phép chỉnh sửa Báo giá khi đang ở trạng thái Bản nháp (DRAFT)."
        )

    if not customer or not customer.pk:
        raise ValidationError("Vui lòng chọn khách hàng.")
    if (draft_updated_at or quote.updated_at) != locked_quote.updated_at:
        raise ValidationError("Bản nháp đã thay đổi. Hãy mở bản mới nhất để đối chiếu trước khi sửa tiếp.")
    effective_issue_date = issue_date or locked_quote.issue_date
    _validate_quote_header_and_items(
        items_data=items_data,
        issue_date=effective_issue_date,
        valid_until=valid_until,
    )

    if locked_quote.customer_id != customer.pk:
        locked_quote.customer = customer
        locked_quote.customer_name_snapshot = customer.name
        locked_quote.customer_tax_code_snapshot = customer.tax_code
        locked_quote.customer_address_snapshot = customer.address
        locked_quote.customer_phone_snapshot = customer.phone
    if locked_quote.issue_date.year != effective_issue_date.year:
        locked_quote.code = generate_document_code(DocumentSequence.DocType.QUOTE, effective_issue_date)
    locked_quote.issue_date = effective_issue_date
    locked_quote.valid_until = valid_until
    locked_quote.notes = (notes or "").strip()
    locked_quote.save(
        update_fields=[
            "customer",
            "customer_name_snapshot",
            "customer_tax_code_snapshot",
            "customer_address_snapshot",
            "customer_phone_snapshot",
            "code",
            "issue_date",
            "valid_until",
            "notes",
            "updated_at",
        ]
    )

    _build_document_items_and_totals(
        locked_quote, QuoteItem, "quote", items_data, list(locked_quote.items.all()), lock_unit_price=True
    )
    return locked_quote


@transaction.atomic
def transition_quote_status(quote: Quote, target_status: str) -> Quote:
    """Chuyển trạng thái Báo giá theo State Machine: DRAFT -> SENT | CANCELLED, SENT -> CANCELLED."""
    locked_quote = Quote.objects.select_for_update().get(pk=quote.pk)
    if locked_quote.status == target_status:
        return locked_quote

    allowed_targets = ALLOWED_QUOTE_TRANSITIONS.get(locked_quote.status, frozenset())
    if target_status not in allowed_targets:
        raise ValidationError(
            f"Không thể chuyển trạng thái Báo giá từ '{locked_quote.get_status_display()}' "
            f"sang '{Quote.Status(target_status).label if target_status in Quote.Status.values else target_status}'."
        )

    if target_status == Quote.Status.SENT and not locked_quote.items.exists():
        raise ValidationError("Báo giá phải có tối thiểu 1 dòng hàng trước khi gửi khách hàng.")

    locked_quote.status = target_status
    locked_quote.save(update_fields=["status", "updated_at"])
    return locked_quote


@transaction.atomic
def delete_quote(quote: Quote) -> None:
    """Chỉ cho phép xóa Báo giá ở trạng thái Bản nháp (DRAFT)."""
    locked_quote = Quote.objects.select_for_update().get(pk=quote.pk)
    if locked_quote.status != Quote.Status.DRAFT:
        raise ValidationError(
            "Chỉ được phép xóa Báo giá ở trạng thái Bản nháp (DRAFT). "
            "Với báo giá đã gửi, hãy sử dụng chức năng Hủy báo giá."
        )
    locked_quote.delete()


# ==============================================================================
# NGHIỆP VỤ HÓA ĐƠN & CHUYỂN ĐỔI BÁO GIÁ (INVOICE SERVICES & STATE MACHINE)
# ==============================================================================


def _validate_invoice_header_and_items(
    *,
    items_data: Sequence[DocumentLineInput],
    issue_date: date,
    due_date: date | None,
) -> None:
    if not items_data:
        raise ValidationError("Phiếu bán hàng phải có tối thiểu 1 dòng hàng.")
    if due_date is not None and due_date < issue_date:
        raise ValidationError("Hạn thanh toán không được nhỏ hơn ngày lập phiếu bán hàng.")


@transaction.atomic
def create_invoice(
    *,
    created_by_name: str = "Hệ thống",
    customer: Customer,
    items_data: Sequence[DocumentLineInput],
    issue_date: date | None = None,
    due_date: date | None = None,
    agreed_payment_method: str = "",
    notes: str = "",
) -> Invoice:
    """
    Lập Phiếu bán hàng trực tiếp ở trạng thái DRAFT:
    - Sinh mã HD-YYYY-XXXX an toàn đồng thời.
    - Chưa ghi nhận công nợ (amount_paid = 0, amount_due = 0).
    """
    if not customer or not customer.pk:
        raise ValidationError("Vui lòng chọn khách hàng.")
    effective_issue_date = issue_date or timezone.localdate()
    if agreed_payment_method and agreed_payment_method not in Payment.Method.values:
        raise ValidationError("Hình thức thanh toán thỏa thuận không hợp lệ.")
    _validate_invoice_header_and_items(
        items_data=items_data,
        issue_date=effective_issue_date,
        due_date=due_date,
    )

    code = generate_document_code(DocumentSequence.DocType.INVOICE, effective_issue_date)
    invoice = Invoice.objects.create(
        code=code,
        created_by_name=created_by_name,
        customer=customer,
        customer_name_snapshot=customer.name,
        customer_tax_code_snapshot=customer.tax_code,
        customer_address_snapshot=customer.address,
        customer_phone_snapshot=customer.phone,
        issue_date=effective_issue_date,
        due_date=due_date,
        agreed_payment_method=agreed_payment_method,
        status=Invoice.Status.DRAFT,
        notes=(notes or "").strip(),
        amount_paid=Decimal("0"),
        amount_due=Decimal("0"),
    )
    _build_document_items_and_totals(invoice, InvoiceItem, "invoice", items_data)
    return invoice


@transaction.atomic
def update_invoice(
    invoice: Invoice,
    *,
    draft_updated_at: datetime | None = None,
    customer: Customer,
    items_data: Sequence[DocumentLineInput],
    issue_date: date | None = None,
    due_date: date | None = None,
    agreed_payment_method: str | None = None,
    notes: str = "",
) -> Invoice:
    """Cập nhật Phiếu bán hàng khi còn ở trạng thái DRAFT. Khóa cứng sau khi phát hành."""
    locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if locked_invoice.status != Invoice.Status.DRAFT:
        raise ValidationError(
            "Chỉ được phép chỉnh sửa Phiếu bán hàng khi đang ở trạng thái Bản nháp (DRAFT)."
        )

    if not customer or not customer.pk:
        raise ValidationError("Vui lòng chọn khách hàng.")
    if (draft_updated_at or invoice.updated_at) != locked_invoice.updated_at:
        raise ValidationError("Bản nháp đã thay đổi. Hãy mở bản mới nhất để đối chiếu trước khi sửa tiếp.")
    effective_issue_date = issue_date or locked_invoice.issue_date
    _validate_invoice_header_and_items(
        items_data=items_data,
        issue_date=effective_issue_date,
        due_date=due_date,
    )

    existing_items = list(locked_invoice.items.all())
    if locked_invoice.source_quote_id:
        # A metadata edit must never reprice a quotation, including historical drafts.
        if customer.pk != locked_invoice.customer_id or len(items_data) != len(existing_items) or any(
            (line.product.pk, line.quantity, line.unit_price, line.discount_percent)
            != (old.product_id, old.quantity, old.unit_price, old.discount_percent)
            or (line.tax_rate is not None and line.tax_rate != old.tax_rate)
            for line, old in zip(items_data, existing_items)
        ):
            raise ValidationError("Khách hàng và dòng hàng đã chốt theo báo giá gốc.")

    if locked_invoice.customer_id != customer.pk:
        locked_invoice.customer = customer
        locked_invoice.customer_name_snapshot = customer.name
        locked_invoice.customer_tax_code_snapshot = customer.tax_code
        locked_invoice.customer_address_snapshot = customer.address
        locked_invoice.customer_phone_snapshot = customer.phone
    if locked_invoice.issue_date.year != effective_issue_date.year:
        locked_invoice.code = generate_document_code(DocumentSequence.DocType.INVOICE, effective_issue_date)
    locked_invoice.issue_date = effective_issue_date
    locked_invoice.due_date = due_date
    if agreed_payment_method is not None:
        if agreed_payment_method and agreed_payment_method not in Payment.Method.values:
            raise ValidationError("Hình thức thanh toán thỏa thuận không hợp lệ.")
        locked_invoice.agreed_payment_method = agreed_payment_method
    locked_invoice.notes = (notes or "").strip()
    locked_invoice.save(
        update_fields=[
            "customer",
            "customer_name_snapshot",
            "customer_tax_code_snapshot",
            "customer_address_snapshot",
            "customer_phone_snapshot",
            "code",
            "issue_date",
            "due_date",
            "agreed_payment_method",
            "notes",
            "updated_at",
        ]
    )

    if not locked_invoice.source_quote_id:
        _build_document_items_and_totals(locked_invoice, InvoiceItem, "invoice", items_data, existing_items)
    return locked_invoice


@transaction.atomic
def convert_quote_to_invoice(
    quote: Quote,
    *,
    created_by_name: str = "Hệ thống",
    issue_date: date | None = None,
    due_date: date | None = None,
) -> Invoice:
    """
    Chuyển đổi 1-1 Báo giá (SENT) thành Phiếu bán hàng (DRAFT):
    - Kế thừa toàn bộ Snapshot khách hàng và dòng hàng từ Báo giá.
    - Khóa Báo giá ở trạng thái CONVERTED.
    - Chặn chuyển đổi trùng bằng kiểm tra trạng thái + ràng buộc duy nhất trên phiếu còn hiệu lực.
    """
    locked_quote = Quote.objects.select_for_update().get(pk=quote.pk)

    if locked_quote.sales_documents.exclude(status=Invoice.Status.CANCELLED).exists() or (
        locked_quote.status == Quote.Status.CONVERTED
    ):
        raise ValidationError(
            f"Báo giá '{locked_quote.code}' đã được chuyển thành Phiếu bán hàng trước đó, không thể chuyển đổi trùng."
        )

    if locked_quote.status != Quote.Status.SENT:
        raise ValidationError(
            "Chỉ được chuyển Báo giá sang Phiếu bán hàng khi Báo giá đang ở trạng thái Đã gửi khách (SENT)."
        )

    quote_items = list(locked_quote.items.select_related("product").order_by("line_order", "id"))
    if locked_quote.discount_percent is None:
        raise ValidationError("Báo giá cũ có nhiều mức chiết khấu. Hãy lập báo giá mới với một mức chung.")
    if not quote_items:
        raise ValidationError("Báo giá không có dòng hàng nào để chuyển thành Phiếu bán hàng.")
    for item in quote_items:
        validate_quantity(item.quantity)

    effective_issue_date = issue_date or timezone.localdate()
    if due_date is not None and due_date < effective_issue_date:
        raise ValidationError("Hạn thanh toán không được nhỏ hơn ngày lập phiếu bán hàng.")

    invoice_code = generate_document_code(DocumentSequence.DocType.INVOICE, effective_issue_date)
    invoice = Invoice.objects.create(
        code=invoice_code,
        created_by_name=created_by_name,
        discount_percent=locked_quote.discount_percent,
        tax_rate=locked_quote.tax_rate,
        source_quote=locked_quote,
        customer=locked_quote.customer,
        customer_name_snapshot=locked_quote.customer_name_snapshot,
        customer_tax_code_snapshot=locked_quote.customer_tax_code_snapshot,
        customer_address_snapshot=locked_quote.customer_address_snapshot,
        customer_phone_snapshot=locked_quote.customer_phone_snapshot,
        issue_date=effective_issue_date,
        due_date=due_date,
        status=Invoice.Status.DRAFT,
        notes=locked_quote.notes,
        subtotal=locked_quote.subtotal,
        discount_amount=locked_quote.discount_amount,
        net_amount=locked_quote.net_amount,
        tax_amount=locked_quote.tax_amount,
        total_amount=locked_quote.total_amount,
        amount_paid=Decimal("0"),
        amount_due=Decimal("0"),
    )

    InvoiceItem.objects.bulk_create(
        [
            InvoiceItem(
                invoice=invoice,
                product=qi.product,
                line_order=qi.line_order,
                product_name_snapshot=qi.product_name_snapshot,
                sku_snapshot=qi.sku_snapshot,
                sku_at_upgrade=qi.sku_at_upgrade,
                unit_snapshot=qi.unit_snapshot,
                quantity=qi.quantity,
                unit_price=qi.unit_price,
                discount_percent=qi.discount_percent,
                tax_rate=qi.tax_rate,
                line_subtotal=qi.line_subtotal,
                line_discount=qi.line_discount,
                line_net=qi.line_net,
                line_tax=qi.line_tax,
                line_total=qi.line_total,
            )
            for qi in quote_items
        ]
    )

    locked_quote.status = Quote.Status.CONVERTED
    locked_quote.save(update_fields=["status", "updated_at"])
    return invoice


@transaction.atomic
def issue_invoice(invoice: Invoice, *, draft_updated_at: datetime) -> Invoice:
    """Phát hành phiếu bán hàng và ghi nhận công nợ."""
    locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if locked_invoice.status != Invoice.Status.DRAFT:
        raise ValidationError("Chỉ có thể phát hành Phiếu bán hàng đang ở trạng thái Bản nháp (DRAFT).")

    if draft_updated_at != locked_invoice.updated_at:
        raise ValidationError("Bản nháp đã thay đổi. Vui lòng tải lại phiếu và kiểm tra trước khi phát hành.")
    issued_at = timezone.now()
    if locked_invoice.issue_date > timezone.localdate(issued_at):
        raise ValidationError("Ngày lập phiếu không được ở tương lai khi phát hành.")
    if not locked_invoice.items.exists():
        raise ValidationError("Phiếu bán hàng phải có tối thiểu 1 dòng hàng trước khi phát hành.")

    if locked_invoice.discount_percent is None:
        raise ValidationError("Cần chọn chiết khấu chung trước khi phát hành.")
    locked_invoice.internal_number = _next_document_number(
        DocumentSequence.DocType.INVOICE_NUMBER,
        f"{locked_invoice.issue_date.year:04d}",
        limit=MAX_INVOICE_NUMBER,
    )
    locked_invoice.issued_at = issued_at
    locked_invoice.amount_paid = Decimal("0")
    locked_invoice.amount_due = locked_invoice.total_amount
    locked_invoice.status = (
        Invoice.Status.PAID if locked_invoice.amount_due == Decimal("0") else Invoice.Status.UNPAID
    )
    locked_invoice.save(
        update_fields=[
            "status", "internal_number", "issued_at",
            "amount_paid", "amount_due", "updated_at",
        ]
    )
    return locked_invoice


@transaction.atomic
def cancel_invoice(invoice: Invoice, *, reason: str = "") -> Invoice:
    """Giữ lịch sử phiếu hủy và cho phép lập lại từ báo giá gốc."""
    locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if locked_invoice.status != Invoice.Status.UNPAID:
        raise ValidationError("Chỉ được hủy phiếu đã phát hành và chưa thanh toán.")
    if not reason.strip():
        raise ValidationError("Vui lòng nhập lý do hủy phiếu.")
    if locked_invoice.amount_paid > Decimal("0") or locked_invoice.payments.exists():
        raise ValidationError(
            "Không thể hủy Phiếu bán hàng đã phát sinh thanh toán. Vui lòng kiểm tra lại phiếu thu."
        )

    locked_invoice.cancellation_reason = reason.strip()
    locked_invoice.status = Invoice.Status.CANCELLED
    locked_invoice.amount_due = Decimal("0")
    locked_invoice.save(update_fields=["status", "amount_due", "cancellation_reason", "updated_at"])
    if locked_invoice.source_quote_id:
        Quote.objects.filter(pk=locked_invoice.source_quote_id, status=Quote.Status.CONVERTED).update(
            status=Quote.Status.SENT, updated_at=timezone.now()
        )
    return locked_invoice


@transaction.atomic
def delete_invoice(invoice: Invoice) -> None:
    """Chỉ cho phép xóa Phiếu bán hàng ở trạng thái Bản nháp (DRAFT)."""
    locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if locked_invoice.status != Invoice.Status.DRAFT:
        raise ValidationError(
            "Chỉ được phép xóa Phiếu bán hàng ở trạng thái Bản nháp (DRAFT). "
            "Với phiếu bán hàng đã phát hành chưa thu tiền, hãy sử dụng chức năng Hủy phiếu bán hàng."
        )
    if locked_invoice.payments.exists():
        raise ValidationError("Không thể xóa Phiếu bán hàng đã có phiếu thu.")
    source_quote_id = locked_invoice.source_quote_id
    locked_invoice.delete()
    if source_quote_id is not None:
        source_quote = Quote.objects.select_for_update().get(pk=source_quote_id)
        if source_quote.status == Quote.Status.CONVERTED:
            source_quote.status = Quote.Status.SENT
            source_quote.save(update_fields=["status", "updated_at"])


# ==============================================================================
# NGHIỆP VỤ THANH TOÁN & CÔNG NỢ (PAYMENT)
# ==============================================================================


@transaction.atomic
def record_payment(
    *,
    invoice: Invoice,
    amount: Decimal,
    payment_date: date | None = None,
    method: str = Payment.Method.BANK_TRANSFER,
    bank_transaction_code: str = "",
    notes: str = "",
    request_id: UUID | None = None,
    collected_by_name: str = "Hệ thống",
) -> Payment:
    """
    Ghi nhận 1 đợt thanh toán cho Phiếu bán hàng và tự động cập nhật công nợ + trạng thái:
    - Chặn float, chặn amount <= 0, chặn amount > amount_due.
    - Tự động chuyển UNPAID -> PARTIAL hoặc PAID.
    """
    if isinstance(amount, float):
        raise TypeError("Tuyệt đối không dùng kiểu float cho số tiền thanh toán.")
    if not isinstance(amount, Decimal):
        try:
            amount = Decimal(str(amount))
        except InvalidOperation as exc:
            raise ValidationError("Số tiền thanh toán không hợp lệ.") from exc
    if not amount.is_finite():
        raise ValidationError("Số tiền thanh toán không hợp lệ.")

    if abs(amount) > MAX_VND:
        raise ValidationError("Số tiền thanh toán vượt quá giới hạn 18 chữ số.")
    if amount <= Decimal("0"):
        raise ValidationError("Số tiền thanh toán phải lớn hơn 0 VNĐ.")
    if amount != amount.to_integral_value():
        raise ValidationError("Số tiền thanh toán VNĐ phải là số nguyên.")

    if method not in (Payment.Method.CASH, Payment.Method.BANK_TRANSFER):
        raise ValidationError("Phương thức thanh toán không hợp lệ.")

    if method == Payment.Method.BANK_TRANSFER:
        bank_transaction_code = (bank_transaction_code or "").strip()
        if len(bank_transaction_code) > Payment._meta.get_field("bank_transaction_code").max_length:
            raise ValidationError("Mã giao dịch ngân hàng tối đa 64 ký tự.")
    else:
        bank_transaction_code = ""

    today = timezone.localdate()
    received_on = payment_date or today
    locked_invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    payment_data = {
        "payment_date": received_on,
        "collected_by_name": collected_by_name,
        "amount": amount,
        "method": method,
        "bank_transaction_code": bank_transaction_code,
        "notes": (notes or "").strip(),
    }
    if request_id is not None:
        existing = locked_invoice.payments.filter(request_id=request_id).first()
        if existing is not None:
            if any(getattr(existing, field) != value for field, value in payment_data.items()):
                raise ValidationError("Phiếu thu này đã được ghi nhận. Tải lại phiếu bán hàng để lập phiếu mới.")
            return existing

    if received_on > today:
        raise ValidationError("Ngày thu thực tế phải là hôm nay hoặc một ngày trước đó.")
    if locked_invoice.status not in (Invoice.Status.UNPAID, Invoice.Status.PARTIAL):
        raise ValidationError(
            f"Không thể ghi nhận thanh toán cho Phiếu bán hàng đang ở trạng thái '{locked_invoice.get_status_display()}'."
        )

    if amount > locked_invoice.amount_due:
        formatted_due = f"{int(locked_invoice.amount_due):,}".replace(",", ".")
        raise ValidationError(
            f"Số tiền thanh toán không được vượt quá công nợ còn lại ({formatted_due} ₫)."
        )

    # Chỉ cấp số sau khi xác nhận đây là một đợt thu mới và hợp lệ.
    day = received_on.strftime("%Y%m%d")
    number = _next_document_number(DocumentSequence.DocType.RECEIPT, day)
    payment = locked_invoice.payments.create(
        receipt_number=f"PT-{day}-{number:03d}", request_id=request_id, **payment_data,
    )
    total_paid = locked_invoice.payments.aggregate(total=Sum("amount"))["total"]
    new_due = locked_invoice.total_amount - total_paid

    locked_invoice.amount_paid = total_paid
    locked_invoice.amount_due = new_due
    locked_invoice.status = Invoice.Status.PAID if new_due == Decimal("0") else Invoice.Status.PARTIAL
    locked_invoice.save(update_fields=["amount_paid", "amount_due", "status", "updated_at"])
    return payment


# ==============================================================================
# THỐNG KÊ DASHBOARD TÀI CHÍNH
# ==============================================================================


def get_dashboard_summary() -> dict:
    """Tổng hợp các chỉ số KPI tài chính bằng Decimal (không dùng float)."""
    today = timezone.localdate()
    issued_statuses = [
        Invoice.Status.UNPAID,
        Invoice.Status.PARTIAL,
        Invoice.Status.PAID,
    ]
    open_debt_statuses = [Invoice.Status.UNPAID, Invoice.Status.PARTIAL]

    # SQLite integer SUM can overflow across many invoices even when each invoice is valid.
    total_invoiced_revenue = total_collected = total_receivable = Decimal("0")
    amounts = Invoice.objects.filter(status__in=issued_statuses).values_list(
        "total_amount", "amount_paid", "amount_due", "status"
    )
    for total, paid, due, status in amounts.iterator():
        total_invoiced_revenue += total
        total_collected += paid
        if status in open_debt_statuses:
            total_receivable += due

    unpaid_partial_count = Invoice.objects.filter(status__in=open_debt_statuses).count()
    overdue_invoices_count = Invoice.objects.filter(
        status__in=open_debt_statuses,
        due_date__lt=today,
    ).count()
    draft_sent_quotes_count = Quote.objects.filter(
        status__in=[Quote.Status.DRAFT, Quote.Status.SENT]
    ).count()

    return {
        "total_invoiced_revenue": total_invoiced_revenue,
        "total_collected": total_collected,
        "total_receivable": total_receivable,
        "unpaid_partial_count": unpaid_partial_count,
        "overdue_invoices_count": overdue_invoices_count,
        "draft_sent_quotes_count": draft_sent_quotes_count,
        "total_quotes_count": Quote.objects.count(),
        "total_invoices_count": Invoice.objects.count(),
    }
