from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import F, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from billing.filters import InvoiceFilter, PaymentFilter, QuoteFilter
from billing.forms import (
    InvoiceForm,
    InvoiceIssueForm,
    PaymentForm,
    QuoteForm,
    parse_document_items_from_post,
)
from config.pagination import paginate
from billing.models import Invoice, Payment, Quote
from billing.pdf import build_document_pdf_context, render_document_pdf_response
from billing.services import (
    cancel_invoice,
    convert_quote_to_invoice,
    create_invoice,
    create_quote,
    delete_invoice,
    delete_quote,
    issue_invoice,
    record_payment,
    transition_quote_status,
    update_invoice,
    update_quote,
)
from billing.utils_vn_money import document_amount_in_words
from catalog.models import Customer, Product


def _operator(request):
    return f"{request.user.last_name} {request.user.first_name}".strip() or request.user.get_username()


def _editor_settings(request, form):
    doc = form.instance
    editing = bool(doc.pk)
    discount = doc.discount_percent if editing else Decimal("0")
    locked = bool(getattr(doc, "source_quote_id", None))
    return {
        "discount": format(discount.normalize(), "f") if discount is not None else "",
        "locked": locked,
        "priceLocked": isinstance(doc, Quote),
        "maxRows": settings.DOCUMENT_MAX_ROWS,
        "lockedTotals": {
            "subtotal": str(doc.subtotal),
            "discountPercent": format(doc.discount_percent.normalize(), "f") if doc.discount_percent is not None else None,
            "discount": str(doc.discount_amount),
            "total": str(doc.total_amount),
        } if locked else None,
    }


def _is_htmx(request: HttpRequest) -> bool:
    return request.headers.get("HX-Request") == "true" and request.headers.get("HX-History-Restore-Request") != "true"


def _build_products_catalog_data(extra_product_ids: set[int] | None = None) -> list[dict]:
    """Chỉ gửi dữ liệu cần thiết để chọn sản phẩm và tự điền đơn giá."""
    if extra_product_ids:
        qs = Product.objects.filter(Q(is_active=True) | Q(pk__in=extra_product_ids))
    else:
        qs = Product.objects.filter(is_active=True)

    return [
        {
            "id": str(p.pk),
            "sku": p.sku,
            "name": p.name,
            "unit": p.unit,
            "unit_price": str(int(p.unit_price)),
            "default_discount_percent": format(p.default_discount_percent.normalize(), "f"),
            "is_active": p.is_active,
        }
        for p in qs.order_by("sku", "name")
    ]


def _default_empty_row() -> dict:
    return {
        "item_id": "",
        "product_id": "",
        "quantity": "1",
        "unit_price": "0",
        "discount_percent": "0",
    }


def _items_to_raw_rows(items) -> list[dict]:
    return [
        {
            "item_id": str(item.pk),
            "product_id": str(item.product_id),
            "quantity": format(item.quantity.normalize(), "f"),
            "unit_price": str(int(item.unit_price)),
            "discount_percent": format(item.discount_percent.normalize(), "f"),
            "name": item.product_name_snapshot,
            "sku": item.sku_snapshot,
            "unit": item.unit_snapshot,
        }
        for item in items
    ] or [_default_empty_row()]


# ==============================================================================
# QUẢN LÝ BÁO GIÁ (QUOTE VIEWS)
# ==============================================================================


def quote_list(request: HttpRequest) -> HttpResponse:
    queryset = Quote.objects.select_related("customer").all()
    quote_filter = QuoteFilter(request.GET, queryset=queryset)
    quotes = paginate(request, quote_filter.qs)

    context = {
        "active_nav": "quotes",
        "filter": quote_filter,
        "quotes": quotes,
        "customers": Customer.objects.order_by("code"),
        "total_count": Quote.objects.count(),
        "draft_count": Quote.objects.filter(status=Quote.Status.DRAFT).count(),
        "sent_count": Quote.objects.filter(status=Quote.Status.SENT).count(),
        "filtered_count": quotes.paginator.count,
        "status_choices": Quote.Status.choices,
        "query_q": request.GET.get("q", ""),
        "query_status": request.GET.get("status", ""),
        "query_customer": request.GET.get("customer", ""),
        "query_date_from": request.GET.get("issue_date_from", ""),
        "query_date_to": request.GET.get("issue_date_to", ""),
    }
    if _is_htmx(request):
        return render(request, "billing/partials/quote_table.html", context)
    return render(request, "billing/quote_list.html", context)


def quote_create(request: HttpRequest) -> HttpResponse:
    products_data = _build_products_catalog_data()
    item_errors: list[str] = []
    initial_rows = [_default_empty_row()]

    if request.method == "POST":
        form = QuoteForm(request.POST)
        items_data, item_errors, raw_rows = parse_document_items_from_post(
            request.POST, doc_label="Báo giá", lock_unit_price=True
        )
        if raw_rows:
            initial_rows = raw_rows

        if form.is_valid() and not item_errors:
            try:
                quote = create_quote(
                    created_by_name=_operator(request),
                    customer=form.cleaned_data["customer"],
                    items_data=items_data,
                    issue_date=form.cleaned_data["issue_date"],
                    valid_until=form.cleaned_data.get("valid_until"),
                    notes=form.cleaned_data.get("notes", ""),
                )
                messages.success(
                    request,
                    f"Đã tạo Báo giá '{quote.code}' ở trạng thái Bản nháp thành công.",
                )
                return redirect("billing:quote_detail", pk=quote.pk)
            except ValidationError as exc:
                item_errors.extend(exc.messages)
    else:
        form = QuoteForm()

    return render(
        request,
        "billing/quote_form.html",
        {
            "active_nav": "quotes",
            "form": form,
            "is_edit": False,
            "page_title": "Lập báo giá mới",
            "products_catalog": products_data,
            "initial_rows": initial_rows,
            "editor_settings": _editor_settings(request, form),
            "item_errors": item_errors,
        },
    )


def quote_update(request: HttpRequest, pk: int) -> HttpResponse:
    quote = get_object_or_404(Quote.objects.prefetch_related("items__product"), pk=pk)
    if quote.status != Quote.Status.DRAFT:
        messages.error(
            request,
            f"Báo giá '{quote.code}' đang ở trạng thái '{quote.get_status_display()}' nên không thể chỉnh sửa.",
        )
        return redirect("billing:quote_detail", pk=quote.pk)

    existing_product_ids = {item.product_id for item in quote.items.all()}
    products_data = _build_products_catalog_data(extra_product_ids=existing_product_ids)
    item_errors: list[str] = []

    if request.method == "POST":
        form = QuoteForm(request.POST, instance=quote)
        items_data, item_errors, raw_rows = parse_document_items_from_post(
            request.POST,
            allowed_product_ids=existing_product_ids,
            doc_label="Báo giá",
            lock_unit_price=True,
            existing_items=list(quote.items.all()),
        )
        initial_rows = raw_rows or [_default_empty_row()]

        if form.is_valid() and not item_errors:
            try:
                updated_quote = update_quote(
                    quote,
                    draft_updated_at=form.cleaned_data["draft_updated_at"],
                    customer=form.cleaned_data["customer"],
                    items_data=items_data,
                    issue_date=form.cleaned_data["issue_date"],
                    valid_until=form.cleaned_data.get("valid_until"),
                    notes=form.cleaned_data.get("notes", ""),
                )
                messages.success(
                    request,
                    f"Đã cập nhật Báo giá '{updated_quote.code}' thành công.",
                )
                return redirect("billing:quote_detail", pk=updated_quote.pk)
            except ValidationError as exc:
                item_errors.extend(exc.messages)
    else:
        form = QuoteForm(instance=quote)
        initial_rows = _items_to_raw_rows(quote.items.all())

    return render(
        request,
        "billing/quote_form.html",
        {
            "active_nav": "quotes",
            "form": form,
            "quote": quote,
            "is_edit": True,
            "page_title": f"Chỉnh sửa báo giá {quote.code}",
            "products_catalog": products_data,
            "initial_rows": initial_rows,
            "editor_settings": _editor_settings(request, form),
            "item_errors": item_errors,
        },
    )


def quote_detail(request: HttpRequest, pk: int) -> HttpResponse:
    quote = get_object_or_404(
        Quote.objects.select_related("customer").prefetch_related("items__product"),
        pk=pk,
    )
    return render(
        request,
        "billing/quote_detail.html",
        {
            "active_nav": "quotes",
            "quote": quote,
            "items": quote.items.all(),
            "converted_invoice": quote.sales_documents.exclude(status=Invoice.Status.CANCELLED).first(),
            "cancelled_invoices": quote.sales_documents.filter(status=Invoice.Status.CANCELLED),
            "company": settings.COMPANY_INFO,
            "total_in_words": document_amount_in_words(quote.total_amount),
        },
    )


@require_POST
def quote_transition(request: HttpRequest, pk: int) -> HttpResponse:
    quote = get_object_or_404(Quote, pk=pk)
    target_status = (request.POST.get("target_status") or "").strip()
    try:
        updated = transition_quote_status(quote, target_status)
        messages.success(
            request,
            f"Đã chuyển Báo giá '{updated.code}' sang trạng thái: {updated.get_status_display()}.",
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("billing:quote_detail", pk=quote.pk)


@require_POST
def quote_convert_to_invoice(request: HttpRequest, pk: int) -> HttpResponse:
    quote = get_object_or_404(Quote, pk=pk)
    try:
        invoice = convert_quote_to_invoice(quote, created_by_name=_operator(request))
        messages.success(
            request,
            f"Đã chuyển toàn bộ Báo giá '{quote.code}' thành Phiếu bán hàng nháp '{invoice.code}'. "
            "Kiểm tra phiếu rồi phát hành để ghi nhận thanh toán.",
        )
        return redirect("billing:invoice_detail", pk=invoice.pk)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("billing:quote_detail", pk=quote.pk)


@require_POST
def quote_delete(request: HttpRequest, pk: int) -> HttpResponse:
    quote = get_object_or_404(Quote, pk=pk)
    code = quote.code
    try:
        delete_quote(quote)
        messages.success(request, f"Đã xóa Báo giá nháp '{code}'.")
        return redirect("billing:quote_list")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("billing:quote_detail", pk=quote.pk)


@require_GET
def quote_vn_words(request: HttpRequest) -> HttpResponse:
    """Endpoint HTMX trả về số tiền bằng chữ tiếng Việt chuẩn từ backend."""
    raw_amount = (request.GET.get("amount") or "0").strip()
    try:
        amount = Decimal(raw_amount)
    except InvalidOperation:
        amount = Decimal("0")
    if not amount.is_finite() or abs(amount) >= Decimal("1e21"):
        amount = Decimal("0")
    try:
        words = document_amount_in_words(amount)
    except (ValueError, TypeError, InvalidOperation):
        words = "Không đồng"
    return HttpResponse(words)


# ==============================================================================
# QUẢN LÝ HÓA ĐƠN & THANH TOÁN (INVOICE & PAYMENT VIEWS)
# ==============================================================================


def invoice_list(request: HttpRequest) -> HttpResponse:
    queryset = Invoice.objects.select_related("customer", "source_quote").all()
    invoice_filter = InvoiceFilter(request.GET, queryset=queryset)
    invoices = paginate(request, invoice_filter.qs)

    context = {
        "active_nav": "invoices",
        "filter": invoice_filter,
        "invoices": invoices,
        "customers": Customer.objects.order_by("code"),
        "total_count": Invoice.objects.count(),
        "unpaid_partial_count": Invoice.objects.filter(
            status__in=[Invoice.Status.UNPAID, Invoice.Status.PARTIAL]
        ).count(),
        "paid_count": Invoice.objects.filter(status=Invoice.Status.PAID).count(),
        "filtered_count": invoices.paginator.count,
        "status_choices": InvoiceFilter.status_options,
        "query_q": request.GET.get("q", ""),
        "query_status": request.GET.get("status", ""),
        "query_customer": request.GET.get("customer", ""),
        "query_date_from": request.GET.get("issue_date_from", ""),
        "query_date_to": request.GET.get("issue_date_to", ""),
    }
    if _is_htmx(request):
        return render(request, "billing/partials/invoice_table.html", context)
    return render(request, "billing/invoice_list.html", context)


def invoice_create(request: HttpRequest) -> HttpResponse:
    products_data = _build_products_catalog_data()
    item_errors: list[str] = []
    initial_rows = [_default_empty_row()]

    if request.method == "POST":
        form = InvoiceForm(request.POST)
        items_data, item_errors, raw_rows = parse_document_items_from_post(
            request.POST, doc_label="Phiếu bán hàng"
        )
        if raw_rows:
            initial_rows = raw_rows

        if form.is_valid() and not item_errors:
            try:
                invoice = create_invoice(
                    created_by_name=_operator(request),
                    customer=form.cleaned_data["customer"],
                    items_data=items_data,
                    issue_date=form.cleaned_data["issue_date"],
                    due_date=form.cleaned_data.get("due_date"),
                    agreed_payment_method=form.cleaned_data["agreed_payment_method"],
                    notes=form.cleaned_data.get("notes", ""),
                )
                messages.success(
                    request,
                    f"Đã tạo Phiếu bán hàng '{invoice.code}' ở trạng thái Bản nháp thành công.",
                )
                return redirect("billing:invoice_detail", pk=invoice.pk)
            except ValidationError as exc:
                item_errors.extend(exc.messages)
    else:
        form = InvoiceForm()

    return render(
        request,
        "billing/invoice_form.html",
        {
            "active_nav": "invoices",
            "form": form,
            "is_edit": False,
            "page_title": "Lập phiếu bán hàng mới",
            "products_catalog": products_data,
            "initial_rows": initial_rows,
            "editor_settings": _editor_settings(request, form),
            "item_errors": item_errors,
        },
    )


def invoice_update(request: HttpRequest, pk: int) -> HttpResponse:
    invoice = get_object_or_404(Invoice.objects.prefetch_related("items__product"), pk=pk)
    if invoice.status != Invoice.Status.DRAFT:
        messages.error(
            request,
            f"Phiếu bán hàng '{invoice.code}' đang ở trạng thái '{invoice.get_status_display()}' nên đã khóa chỉnh sửa.",
        )
        return redirect("billing:invoice_detail", pk=invoice.pk)

    existing_product_ids = {item.product_id for item in invoice.items.all()}
    products_data = _build_products_catalog_data(extra_product_ids=existing_product_ids)
    item_errors: list[str] = []

    if request.method == "POST":
        form = InvoiceForm(request.POST, instance=invoice)
        items_data, item_errors, raw_rows = parse_document_items_from_post(
            request.POST,
            allowed_product_ids=existing_product_ids,
            doc_label="Phiếu bán hàng",
        )
        initial_rows = raw_rows or [_default_empty_row()]

        if form.is_valid() and not item_errors:
            try:
                updated_invoice = update_invoice(
                    invoice,
                    draft_updated_at=form.cleaned_data["draft_updated_at"],
                    customer=form.cleaned_data["customer"],
                    items_data=items_data,
                    issue_date=form.cleaned_data["issue_date"],
                    due_date=form.cleaned_data.get("due_date"),
                    agreed_payment_method=form.cleaned_data["agreed_payment_method"],
                    notes=form.cleaned_data.get("notes", ""),
                )
                messages.success(
                    request,
                    f"Đã cập nhật Phiếu bán hàng '{updated_invoice.code}' thành công.",
                )
                return redirect("billing:invoice_detail", pk=updated_invoice.pk)
            except ValidationError as exc:
                item_errors.extend(exc.messages)
    else:
        form = InvoiceForm(instance=invoice)
    if request.method != "POST" or invoice.source_quote_id:
        if request.method == "POST":
            invoice.refresh_from_db()
        initial_rows = _items_to_raw_rows(invoice.items.all())

    return render(
        request,
        "billing/invoice_form.html",
        {
            "active_nav": "invoices",
            "form": form,
            "invoice": invoice,
            "is_edit": True,
            "page_title": f"Chỉnh sửa phiếu bán hàng {invoice.code}",
            "products_catalog": products_data,
            "initial_rows": initial_rows,
            "editor_settings": _editor_settings(request, form),
            "item_errors": item_errors,
        },
    )


def invoice_detail(request: HttpRequest, pk: int) -> HttpResponse:
    invoice = get_object_or_404(
        Invoice.objects.select_related("customer", "source_quote")
        .prefetch_related("items__product"),
        pk=pk,
    )
    can_pay = request.user.has_perm("billing.add_payment") and invoice.status in (
        Invoice.Status.UNPAID, Invoice.Status.PARTIAL
    )
    can_view_payments = request.user.has_perm("billing.view_payment")
    payment_form = None
    if can_pay:
        saved_payment_data = request.session.pop(f"payment_form_data_{invoice.pk}", None)
        if saved_payment_data is not None:
            payment_form = PaymentForm(saved_payment_data)
        else:
            payment_form = PaymentForm(initial={"method": invoice.agreed_payment_method or Payment.Method.BANK_TRANSFER})
        payment_form.fields["amount"].widget.attrs["max"] = str(int(invoice.amount_due))

    return render(
        request,
        "billing/invoice_detail.html",
        {
            "active_nav": "invoices",
            "invoice": invoice,
            "items": invoice.items.all(),
            "payments": paginate(request, invoice.payments.all()) if can_view_payments else None,
            "show_payment_panel": can_pay or can_view_payments,
            "payment_form": payment_form,
            "can_pay": can_pay,
            "company": settings.COMPANY_INFO,
            "total_in_words": document_amount_in_words(invoice.total_amount),
        },
    )


@require_POST
def invoice_issue(request: HttpRequest, pk: int) -> HttpResponse:
    invoice = get_object_or_404(Invoice, pk=pk)
    form = InvoiceIssueForm(request.POST)
    if not form.is_valid():
        messages.error(request, form.errors["draft_updated_at"][0])
        return redirect("billing:invoice_detail", pk=invoice.pk)

    try:
        issued = issue_invoice(invoice, draft_updated_at=form.cleaned_data["draft_updated_at"])
        if issued.status == Invoice.Status.PAID:
            messages.success(
                request,
                f"Đã phát hành nội bộ Phiếu bán hàng '{issued.code}'. Tổng tiền 0 ₫, không phát sinh công nợ.",
            )
        else:
            messages.success(
                request,
                f"Đã phát hành nội bộ Phiếu bán hàng '{issued.code}'. "
                "Có thể ghi nhận từng đợt thanh toán trên phiếu bán hàng này.",
            )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("billing:invoice_detail", pk=invoice.pk)


@require_POST
def invoice_cancel(request: HttpRequest, pk: int) -> HttpResponse:
    invoice = get_object_or_404(Invoice, pk=pk)
    try:
        cancelled = cancel_invoice(invoice, reason=request.POST.get("reason", ""))
        messages.info(
            request,
            f"Đã hủy Phiếu bán hàng '{cancelled.code}'.",
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("billing:invoice_detail", pk=invoice.pk)


@require_POST
def invoice_delete(request: HttpRequest, pk: int) -> HttpResponse:
    invoice = get_object_or_404(Invoice.objects.select_related("source_quote"), pk=pk)
    code = invoice.code
    source_quote_code = invoice.source_quote.code if invoice.source_quote_id else None
    try:
        delete_invoice(invoice)
        if source_quote_code:
            messages.success(
                request,
                f"Đã xóa Phiếu bán hàng nháp '{code}' và khôi phục Báo giá '{source_quote_code}' về trạng thái Đã gửi khách.",
            )
        else:
            messages.success(request, f"Đã xóa Phiếu bán hàng nháp '{code}'.")
        return redirect("billing:invoice_list")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("billing:invoice_detail", pk=invoice.pk)


@require_POST
def invoice_add_payment(request: HttpRequest, pk: int) -> HttpResponse:
    invoice = get_object_or_404(Invoice, pk=pk)
    data = request.POST.copy()
    form = PaymentForm(data)
    if form.is_valid():
        try:
            payment = record_payment(
                collected_by_name=_operator(request),
                invoice=invoice,
                amount=form.cleaned_data["amount"],
                request_id=form.cleaned_data["request_id"],
                payment_date=form.cleaned_data["payment_date"],
                method=form.cleaned_data["method"],
                bank_transaction_code=form.cleaned_data["bank_transaction_code"],
                notes=form.cleaned_data.get("notes", ""),
            )
            invoice.refresh_from_db()
            formatted_amt = f"{int(payment.amount):,}".replace(",", ".")
            messages.success(
                request,
                f"Đã lưu phiếu thu {payment.receipt_number} · {formatted_amt} ₫ cho phiếu bán hàng {invoice.code}. "
                f"Trạng thái hiện tại: {invoice.get_status_display()}.",
            )
            return redirect("billing:invoice_detail", pk=invoice.pk)
        except ValidationError as exc:
            for msg in exc.messages:
                messages.error(request, msg)
    else:
        for field_errors in form.errors.values():
            for err in field_errors:
                messages.error(request, err)

    form_data = data.dict()
    if "request_id" in form.errors:
        form_data["request_id"] = str(uuid4())
    request.session[f"payment_form_data_{invoice.pk}"] = form_data
    return redirect("billing:invoice_detail", pk=invoice.pk)


def payment_list(request: HttpRequest) -> HttpResponse:
    """Trang tổng hợp Công nợ phải thu & Lọc lịch sử các đợt Thanh toán (HTMX)."""
    open_invoices = (
        Invoice.objects.select_related("customer")
        .filter(status__in=[Invoice.Status.UNPAID, Invoice.Status.PARTIAL])
        .order_by(F("due_date").asc(nulls_last=True), "-issue_date")
    )
    open_invoices = paginate(request, open_invoices, key="debt_page")
    payment_qs = Payment.objects.select_related("invoice")
    payment_filter = PaymentFilter(request.GET, queryset=payment_qs)
    payments = paginate(request, payment_filter.qs)

    context = {
        "active_nav": "payments",
        "open_invoices": open_invoices,
        "update_debt_nav": _is_htmx(request),
        "payments": payments,
        "filter": payment_filter,
        "filtered_count": payments.paginator.count,
        "customers": Customer.objects.order_by("code"),
        "method_choices": Payment.Method.choices,
        "query_q": request.GET.get("q", ""),
        "query_customer": request.GET.get("customer", ""),
        "query_method": request.GET.get("method", ""),
        "query_date_from": request.GET.get("payment_date_from", ""),
        "query_date_to": request.GET.get("payment_date_to", ""),
    }
    if _is_htmx(request):
        return render(request, "billing/partials/payment_table.html", context)
    return render(request, "billing/payment_list.html", context)


@require_GET
def quote_pdf(request: HttpRequest, pk: int) -> HttpResponse:
    quote = get_object_or_404(Quote.objects.select_related("customer"), pk=pk)
    inline = request.GET.get("inline") == "1"
    return render_document_pdf_response(quote, inline=inline)


@require_GET
def quote_print(request: HttpRequest, pk: int) -> HttpResponse:
    quote = get_object_or_404(Quote.objects.select_related("customer"), pk=pk)
    context = build_document_pdf_context(quote, is_print_preview=True)
    return render(request, "billing/pdf/document_a4.html", context)


@require_GET
def invoice_pdf(request: HttpRequest, pk: int) -> HttpResponse:
    invoice = get_object_or_404(
        Invoice.objects.select_related("customer", "source_quote"), pk=pk
    )
    if invoice.status == Invoice.Status.CANCELLED:
        return redirect("billing:invoice_detail", pk=pk)
    inline = request.GET.get("inline") == "1"
    return render_document_pdf_response(invoice, inline=inline)


@require_GET
def invoice_print(request: HttpRequest, pk: int) -> HttpResponse:
    invoice = get_object_or_404(
        Invoice.objects.select_related("customer", "source_quote"), pk=pk
    )
    if invoice.status == Invoice.Status.CANCELLED:
        return redirect("billing:invoice_detail", pk=pk)
    context = build_document_pdf_context(invoice, is_print_preview=True)
    return render(request, "billing/pdf/document_a4.html", context)
