import re
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django import forms
from django.conf import settings
from django.db.models import Q
from django.http import QueryDict

from billing.models import Invoice, InvoiceItem, Payment, Quote, QuoteItem
from billing.services import DocumentLineInput
from billing.validators import validate_quantity
from catalog.fields import MAX_VND
from catalog.models import Customer, Product

INPUT_CLASS = "input input-bordered w-full bg-white focus:input-primary"
SELECT_CLASS = "select select-bordered w-full bg-white focus:select-primary"
TEXTAREA_CLASS = "textarea textarea-bordered w-full bg-white focus:textarea-primary"


class _BaseDocumentForm(forms.ModelForm):
    """Form nền tảng dùng chung cho Báo giá & Phiếu bán hàng."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["draft_updated_at"] = forms.DateTimeField(
                label="Phiên bản bản nháp", widget=forms.HiddenInput,
                initial=self.instance.updated_at.isoformat(),
                error_messages={
                    "required": "Biểu mẫu cũ. Vui lòng mở lại bản nháp.",
                    "invalid": "Phiên bản không hợp lệ. Vui lòng mở lại bản nháp.",
                },
            )

    def clean_customer(self):
        customer = self.cleaned_data["customer"]
        if not customer.phone.strip() or not customer.address.strip():
            raise forms.ValidationError("Hãy bổ sung điện thoại và địa chỉ trong danh mục khách hàng.")
        return customer

    def _configure_customer_queryset(self):
        if self.instance and self.instance.pk and self.instance.customer_id:
            self.fields["customer"].queryset = Customer.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.customer_id)
            ).order_by("code")
        else:
            self.fields["customer"].queryset = Customer.objects.filter(
                is_active=True
            ).order_by("code")
        self.fields["customer"].empty_label = "Chọn khách hàng"


class QuoteForm(_BaseDocumentForm):
    class Meta:
        model = Quote
        fields = ["customer", "issue_date", "valid_until", "notes"]
        widgets = {
            "customer": forms.Select(attrs={"class": SELECT_CLASS}),
            "issue_date": forms.DateInput(
                attrs={"type": "date", "class": INPUT_CLASS},
                format="%Y-%m-%d",
            ),
            "valid_until": forms.DateInput(
                attrs={"type": "date", "class": INPUT_CLASS},
                format="%Y-%m-%d",
            ),
            "notes": forms.Textarea(
                attrs={
                    "class": TEXTAREA_CLASS,
                    "rows": 3,
                    "placeholder": "Điều khoản thanh toán, thời gian giao hàng, hiệu lực báo giá…",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._configure_customer_queryset()

    def clean(self):
        cleaned = super().clean()
        issue_date = cleaned.get("issue_date")
        valid_until = cleaned.get("valid_until")
        if issue_date and valid_until and valid_until < issue_date:
            self.add_error(
                "valid_until",
                "Ngày hiệu lực không được nhỏ hơn ngày lập báo giá.",
            )
        return cleaned


class InvoiceForm(_BaseDocumentForm):
    class Meta:
        model = Invoice
        fields = [
            "customer", "issue_date", "due_date", "agreed_payment_method", "notes",
        ]
        widgets = {
            "customer": forms.Select(attrs={"class": SELECT_CLASS}),
            "agreed_payment_method": forms.Select(attrs={"class": SELECT_CLASS}),
            "issue_date": forms.DateInput(
                attrs={"type": "date", "class": INPUT_CLASS},
                format="%Y-%m-%d",
            ),
            "due_date": forms.DateInput(
                attrs={"type": "date", "class": INPUT_CLASS},
                format="%Y-%m-%d",
            ),
            "notes": forms.Textarea(
                attrs={
                    "class": TEXTAREA_CLASS,
                    "rows": 3,
                    "placeholder": "Thông tin chuyển khoản, ghi chú cho khách hàng…",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._configure_customer_queryset()
        self.fields["agreed_payment_method"].choices = [
            ("", "Chưa thỏa thuận"),
            *[(value, label) for value, label in self.fields["agreed_payment_method"].choices if value],
        ]

    def clean(self):
        cleaned = super().clean()
        issue_date = cleaned.get("issue_date")
        due_date = cleaned.get("due_date")
        if issue_date and due_date and due_date < issue_date:
            self.add_error(
                "due_date",
                "Hạn thanh toán không được nhỏ hơn ngày lập phiếu bán hàng.",
            )
        return cleaned


class InvoiceIssueForm(forms.Form):
    draft_updated_at = forms.DateTimeField(
        error_messages={
            "required": "Vui lòng phát hành từ trang chi tiết phiếu.",
            "invalid": "Dữ liệu không hợp lệ. Vui lòng tải lại phiếu.",
        },
    )


class VNDInput(forms.TextInput):
    def format_value(self, value):
        value = super().format_value(value)
        if value and re.fullmatch(r"[0-9]{1,18}", value):
            return f"{int(value):,}".replace(",", ".")
        return value

    def value_from_datadict(self, data, files, name):
        value = super().value_from_datadict(data, files, name)
        if value and re.fullmatch(r"[0-9]{1,3}(\.[0-9]{3})+", value):
            return value.replace(".", "")
        return value


class PaymentForm(forms.ModelForm):
    request_id = forms.UUIDField(initial=uuid4, widget=forms.HiddenInput)

    class Meta:
        model = Payment
        fields = ["payment_date", "amount", "method", "bank_transaction_code", "notes"]
        widgets = {
            "payment_date": forms.DateInput(
                attrs={"type": "date", "class": "input input-bordered input-sm w-full bg-white"},
                format="%Y-%m-%d",
            ),
            "amount": VNDInput(
                attrs={
                    "class": "input input-bordered input-sm w-full bg-white text-right tabular-nums",
                    "inputmode": "numeric",
                    "pattern": r"[0-9]{1,3}(\.[0-9]{3}){0,5}|[0-9]{1,18}",
                    "placeholder": "Ví dụ 500.000",
                    "data-vnd-input": "",
                }
            ),
            "method": forms.Select(
                attrs={"class": "select select-bordered select-sm w-full bg-white"}
            ),
            "bank_transaction_code": forms.TextInput(
                attrs={
                    "class": "input input-bordered input-sm w-full bg-white",
                    "placeholder": "Ví dụ FT26360123456",
                }
            ),
            "notes": forms.TextInput(
                attrs={
                    "class": "input input-bordered input-sm w-full bg-white",
                    "placeholder": "Ghi chú đợt thanh toán…",
                }
            ),
        }

    def clean_bank_transaction_code(self) -> str:
        if self.cleaned_data.get("method") != Payment.Method.BANK_TRANSFER:
            return ""
        return self.cleaned_data["bank_transaction_code"]

    def clean_amount(self) -> Decimal:
        amount = self.cleaned_data.get("amount")
        if amount is None or not amount.is_finite() or amount <= Decimal("0"):
            raise forms.ValidationError("Số tiền thanh toán phải lớn hơn 0 VNĐ.")
        if amount != amount.to_integral_value():
            raise forms.ValidationError("Số tiền thanh toán VNĐ phải là số nguyên.")
        return amount


def _parse_decimal(raw_value: str, field_label: str, row_idx: int) -> Decimal:
    text = (raw_value or "").strip()
    if text == "":
        raise ValueError(f"Dòng {row_idx}: Vui lòng nhập {field_label}.")
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Dòng {row_idx}: {field_label} không hợp lệ ('{text}').") from exc
    if not dec.is_finite() or "e" in text.lower():
        raise ValueError(f"Dòng {row_idx}: {field_label} không hợp lệ ('{text}').")
    return dec


def parse_document_items_from_post(
    post_data: QueryDict,
    *,
    allowed_product_ids: set[int] | None = None,
    doc_label: str = "Chứng từ",
    lock_unit_price: bool = False,
    existing_items: Sequence[QuoteItem | InvoiceItem] = (),
) -> tuple[list[DocumentLineInput], list[str], list[dict]]:
    """
    Phân tích và kiểm chứng danh sách dòng hàng động từ POST bằng Decimal.
    Dùng chung cho cả Báo giá và Phiếu bán hàng.
    """
    item_ids = post_data.getlist("item_id")
    product_ids = post_data.getlist("item_product")
    quantities = post_data.getlist("item_quantity")
    unit_prices = post_data.getlist("item_unit_price")
    item_discounts = post_data.getlist("item_discount_percent")
    has_line_discounts = "item_discount_percent" in post_data
    row_count = max(len(product_ids), len(quantities), len(unit_prices), len(item_discounts))

    if row_count > settings.DOCUMENT_MAX_ROWS:
        return [], [f"{doc_label} tối đa {settings.DOCUMENT_MAX_ROWS} dòng hàng."], []
    if row_count == 0:
        return [], [f"{doc_label} phải có tối thiểu 1 dòng hàng."], []

    valid_int_ids: list[int] = []
    for raw_pid in product_ids:
        raw_pid_clean = (raw_pid or "").strip()
        if raw_pid_clean.isascii() and raw_pid_clean.isdecimal() and len(raw_pid_clean) <= 18:
            valid_int_ids.append(int(raw_pid_clean))

    products_by_id = {
        p.pk: p for p in Product.objects.filter(pk__in=valid_int_ids)
    }
    previous_by_id = {item.pk: item for item in existing_items}
    previous_by_order = {item.line_order: item for item in existing_items}

    items_data: list[DocumentLineInput] = []
    errors: list[str] = []
    raw_rows: list[dict] = []

    if "item_tax_rate" in post_data:
        errors.append("Biểu mẫu đã thay đổi. Vui lòng tải lại trang.")

    fallback_disc = Decimal("0.00")
    if not has_line_discounts and "discount_percent" in post_data:
        raw_doc_disc = post_data.get("discount_percent", "0").strip()
        if len(post_data.getlist("discount_percent")) > 1:
            errors.append("Chỉ chọn một tỷ lệ chiết khấu.")
        try:
            fallback_disc = Decimal(raw_doc_disc)
            if (
                "e" in raw_doc_disc.lower()
                or not fallback_disc.is_finite()
                or not 0 <= fallback_disc <= 100
                or fallback_disc != fallback_disc.quantize(Decimal("0.01"))
            ):
                errors.append("Chiết khấu phải từ 0% đến 100% và có tối đa hai chữ số thập phân.")
        except InvalidOperation:
            errors.append("Vui lòng nhập chiết khấu hợp lệ.")
            fallback_disc = Decimal("0.00")

    for idx in range(row_count):
        row_num = idx + 1
        raw_item_id = item_ids[idx] if idx < len(item_ids) else None
        raw_pid = (product_ids[idx] if idx < len(product_ids) else "").strip()
        raw_qty = (quantities[idx] if idx < len(quantities) else "").strip()
        raw_price = (unit_prices[idx] if idx < len(unit_prices) else "").strip()
        raw_disc = (
            (item_discounts[idx] if idx < len(item_discounts) else "").strip()
            if has_line_discounts
            else format(fallback_disc.normalize(), "f")
        )
        raw_rows.append(
            {
                "item_id": raw_item_id,
                "product_id": raw_pid,
                "quantity": raw_qty,
                "unit_price": raw_price,
                "discount_percent": raw_disc,
            }
        )

        if raw_item_id and (not raw_item_id.isascii() or not raw_item_id.isdecimal() or len(raw_item_id) > 19):
            errors.append(f"Dòng {row_num}: Mã dòng hàng không hợp lệ.")
            continue
        if not raw_pid.isascii() or not raw_pid.isdecimal() or len(raw_pid) > 18 or int(raw_pid) not in products_by_id:
            errors.append(f"Dòng {row_num}: Vui lòng chọn sản phẩm/dịch vụ hợp lệ.")
            continue

        product = products_by_id[int(raw_pid)]
        if not product.is_active and (allowed_product_ids is None or product.pk not in allowed_product_ids):
            errors.append(f"Dòng {row_num}: Sản phẩm '{product.sku}' đã ngừng kinh doanh.")
            continue

        previous = None
        if lock_unit_price:
            if raw_item_id is None:
                previous = previous_by_order.get(row_num)
            elif raw_item_id:
                previous = previous_by_id.get(int(raw_item_id))
        expected_price = (
            previous.unit_price
            if (previous is not None and previous.product_id == product.pk)
            else product.unit_price
        )

        try:
            qty = _parse_decimal(raw_qty, "Số lượng", row_num)
            if lock_unit_price and raw_price == "":
                price = expected_price
            else:
                price = _parse_decimal(raw_price, "Đơn giá", row_num)
            validate_quantity(qty)
            line_disc = _parse_decimal(raw_disc, "Chiết khấu (%)", row_num) if has_line_discounts else fallback_disc
        except ValueError as exc:
            errors.append(str(exc))
            continue
        except forms.ValidationError as exc:
            errors.append(f"Dòng {row_num}: {exc.message}")
            continue
        if price < Decimal("0"):
            errors.append(f"Dòng {row_num}: Đơn giá không được nhỏ hơn 0.")
            continue
        if price != price.to_integral_value():
            errors.append(f"Dòng {row_num}: Đơn giá VNĐ phải là số nguyên.")
            continue
        if price > MAX_VND:
            errors.append(f"Dòng {row_num}: Đơn giá vượt quá giới hạn cho phép.")
            continue
        if lock_unit_price and price != expected_price:
            errors.append(f"Dòng {row_num}: Đơn giá báo giá là giá niêm yết, không thể thay đổi.")
            raw_rows[-1].update(unit_price=str(int(expected_price)))
            continue
        if line_disc < Decimal("0") or line_disc > Decimal("100"):
            errors.append(f"Dòng {row_num}: Chiết khấu phải từ 0% đến 100%.")
            continue
        if line_disc != line_disc.quantize(Decimal("0.01")):
            errors.append(f"Dòng {row_num}: Chiết khấu tối đa 2 chữ số thập phân.")
            continue
        # Keep the editor's raw values ungrouped when another field needs correction.
        raw_rows[-1].update(
            quantity=str(int(qty)),
            unit_price=str(int(price)),
            discount_percent=format(line_disc.normalize(), "f"),
        )
        items_data.append(
            DocumentLineInput(
                product=product,
                quantity=qty,
                unit_price=price,
                discount_percent=line_disc,
                item_id=int(raw_item_id or 0) if raw_item_id is not None else None,
            )
        )

    if not items_data and not errors:
        errors.append(f"{doc_label} phải có tối thiểu 1 dòng hàng hợp lệ.")

    return items_data, errors, raw_rows


def parse_quote_items_from_post(
    post_data: QueryDict,
    *,
    allowed_product_ids: set[int] | None = None,
) -> tuple[list[DocumentLineInput], list[str], list[dict]]:
    return parse_document_items_from_post(
        post_data,
        allowed_product_ids=allowed_product_ids,
        doc_label="Báo giá",
    )
