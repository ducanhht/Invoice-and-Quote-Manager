from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from billing.models import Invoice, Quote
from billing.services import (
    DocumentLineInput, cancel_invoice, convert_quote_to_invoice, create_invoice,
    create_quote, delete_quote, issue_invoice, record_payment, transition_quote_status,
    update_invoice, update_quote,
)
from catalog.models import Customer, Product


@pytest.fixture
def sale(db):
    customer = Customer.objects.create(code="KH", name="Minh Anh", phone="0900000000", address="Hà Nội")
    product = Product.objects.create(sku="SP", name="Sổ tay", unit="Quyển", unit_price=5)
    line = DocumentLineInput(product, Decimal(1), Decimal(5), Decimal(10), Decimal(10))
    return customer, line


@pytest.mark.parametrize("kind,model,create", [
    ("quote", Quote, create_quote),
    ("invoice", Invoice, create_invoice),
])
def test_document_quantity_and_price(client, sale, kind, model, create):
    customer, line = sale
    line.product.unit_price = Decimal("2200000")
    line.product.save(update_fields=["unit_price"])
    line = replace(line, unit_price=Decimal("2200000"))
    url = reverse(f"billing:{kind}_create")
    data = {
        "customer": customer.pk, "issue_date": timezone.localdate().isoformat(),
        "item_product": line.product.pk, "item_quantity": "1.01", "item_unit_price": "2200000",
    }
    with pytest.raises(ValidationError, match="Số lượng phải là số nguyên"):
        create(customer=customer, items_data=[replace(line, quantity=Decimal("1.01"))])
    response = client.post(url, data)
    assert "Số lượng phải là số nguyên" in response.content.decode()
    assert not model.objects.exists()

    assert client.post(url, {**data, "item_quantity": "2"}).status_code == 302
    doc = model.objects.get()
    assert doc.total_amount == 4_400_000
    edit = reverse(f"billing:{kind}_update", args=[doc.pk])
    response = client.post(edit, {**data, "draft_updated_at": doc.updated_at.isoformat()})
    assert "Số lượng phải là số nguyên" in response.content.decode()
    item = doc.items.get()
    assert (item.quantity, item.unit_price, item.line_subtotal) == (2, 2_200_000, 4_400_000)


def test_invoice_debt_filters_exclude_drafts_and_paid_invoices(client, sale):
    customer, line = sale
    today = timezone.localdate()
    yesterday = today - timedelta(days=1)
    args = dict(customer=customer, items_data=[line], issue_date=yesterday)
    create_invoice(**args, due_date=yesterday)

    def issued(due):
        draft = create_invoice(**args, due_date=due)
        return issue_invoice(draft, draft_updated_at=draft.updated_at)

    overdue = issued(yesterday)
    due_today = issued(today)
    no_due_date = issued(None)
    paid = issued(yesterday)
    for invoice, amount in [(paid, paid.total_amount), (overdue, Decimal(1))]:
        record_payment(invoice=invoice, amount=amount, payment_date=today, method="CASH")

    url = reverse("billing:invoice_list")
    for status, expected in [
        ("OPEN", {overdue, due_today, no_due_date}),
        ("OVERDUE", {overdue}),
        ("PARTIAL", {overdue}),
        ("PAID", {paid}),
    ]:
        response = client.get(url, {"status": status}, HTTP_HX_REQUEST="true")
        assert set(response.context["invoices"]) == expected
        assert response.context["filtered_count"] == len(expected)


@pytest.mark.parametrize("create", [create_invoice, create_quote])
def test_round_document_once_and_reconcile_lines(sale, create):
    customer, line = sale
    doc = create(customer=customer, items_data=[line, line])
    assert (doc.subtotal, doc.discount_amount, doc.net_amount, doc.tax_amount, doc.total_amount) == (10, 1, 8, 1, 9)
    assert sum(row.line_discount for row in doc.items.all()) == 1
    assert sum(row.line_total for row in doc.items.all()) == 9
    assert sum(row.line_tax for row in doc.items.all()) == doc.tax_amount
    no_discount = replace(line, discount_percent=Decimal(0))
    assert create(customer=customer, items_data=[no_discount] * 2).total_amount == 10
    mixed = create(customer=customer, items_data=[line, no_discount])
    assert mixed.discount_percent == Decimal("5.00")
    assert mixed.discount_amount == Decimal("1")
    assert sum(row.line_discount for row in mixed.items.all()) == Decimal("1")
    assert sum(row.line_total for row in mixed.items.all()) == mixed.total_amount

    # Ví dụ thực tế: (5.04 * 12.285.700 + 7.35 * 4.214.300) / 16.500.000 = 5.63%, CK = 928.950
    prod1 = Product.objects.create(sku="EX-1", name="SP 1", unit="Cái", unit_price=Decimal("12285700"))
    prod2 = Product.objects.create(sku="EX-2", name="SP 2", unit="Cái", unit_price=Decimal("4214300"))
    p1 = DocumentLineInput(prod1, Decimal("1"), prod1.unit_price, Decimal("5.04"), Decimal("10"))
    p2 = DocumentLineInput(prod2, Decimal("1"), prod2.unit_price, Decimal("7.35"), Decimal("10"))
    weighted = create(customer=customer, items_data=[p1, p2])
    assert weighted.subtotal == Decimal("16500000")
    assert weighted.discount_percent == Decimal("5.63")
    assert weighted.discount_amount == Decimal("928950")
    assert weighted.total_amount == Decimal("15571050")
    assert sum(row.line_discount for row in weighted.items.all()) == weighted.discount_amount
    assert sum(row.line_total for row in weighted.items.all()) == weighted.total_amount
    assert sum(row.line_tax for row in weighted.items.all()) == weighted.tax_amount

    # Trường hợp biên làm tròn khi 1 dòng 0% và 1 dòng 100% giá trị nhỏ
    edge_p1 = Product.objects.create(sku="EDGE-1", name="E1", unit="Cái", unit_price=Decimal("19999"))
    edge_p2 = Product.objects.create(sku="EDGE-2", name="E2", unit="Cái", unit_price=Decimal("1"))
    edge = create(
        customer=customer,
        items_data=[
            DocumentLineInput(edge_p1, Decimal("1"), edge_p1.unit_price, Decimal("0.00"), Decimal("10")),
            DocumentLineInput(edge_p2, Decimal("1"), edge_p2.unit_price, Decimal("100.00"), Decimal("10")),
        ],
    )
    assert edge.discount_percent == Decimal("0.01")
    assert edge.discount_amount == Decimal("2")
    assert all(Decimal("0") <= row.line_discount <= row.line_subtotal for row in edge.items.all())
    assert sum(row.line_discount for row in edge.items.all()) == edge.discount_amount
    assert sum(row.line_total for row in edge.items.all()) == edge.total_amount


def test_annual_sequence_survives_edits_and_deletions(sale):
    customer, line = sale
    args = dict(customer=customer, items_data=[line])
    draft = create_quote(**args, issue_date=date(2026, 1, 31))
    assert draft.code == "BG-2026-0001"
    updated = update_quote(draft, **args, issue_date=date(2026, 2, 1))
    assert updated.code == draft.code
    delete_quote(updated)
    assert create_quote(**args, issue_date=date(2026, 2, 1)).code == "BG-2026-0002"
    assert create_quote(**args, issue_date=date(2027, 1, 1)).code == "BG-2027-0001"


def test_cancel_reason_and_replacement_preserve_quote(client, sale):
    customer, line = sale
    quote = create_quote(customer=customer, items_data=[line])
    transition_quote_status(quote, Quote.Status.SENT)
    line.product.unit_price = 50
    line.product.save()
    invoice = convert_quote_to_invoice(quote)
    assert invoice.items.get().unit_price == 5
    with pytest.raises(ValidationError, match="báo giá gốc"):
        update_invoice(invoice, customer=customer, items_data=[replace(line, unit_price=Decimal(50))])
    issued = issue_invoice(invoice, draft_updated_at=invoice.updated_at)
    cancel = reverse("billing:invoice_cancel", args=[issued.pk])
    client.post(cancel, {"reason": "  "})
    issued.refresh_from_db()
    assert issued.status == Invoice.Status.UNPAID
    client.post(cancel, {"reason": "Sai hạn thanh toán"})
    issued.refresh_from_db()
    assert issued.status == Invoice.Status.CANCELLED and issued.amount_due == 0
    assert issued.cancellation_reason == "Sai hạn thanh toán"
    for endpoint in ["invoice_pdf", "invoice_print"]:
        assert client.get(reverse("billing:" + endpoint, args=[issued.pk])).status_code == 302
    replacement = convert_quote_to_invoice(quote)
    assert replacement.code != issued.code and quote.sales_documents.count() == 2
    assert replacement.items.get().unit_price == 5
    with pytest.raises(ValidationError):
        convert_quote_to_invoice(quote)
    replacement = issue_invoice(replacement, draft_updated_at=replacement.updated_at)
    record_payment(invoice=replacement, amount=Decimal(1))
    with pytest.raises(ValidationError):
        cancel_invoice(replacement, reason="Đã thu một phần")


@pytest.mark.parametrize("rate", ["0", "5", "8", "10"])
def test_web_operator_and_internal_product_rates(client, sale, rate):
    customer, line = sale
    line.product.unit_price = Decimal("300")
    line.product.default_tax_rate = Decimal(rate)
    line.product.save()
    second_prod = Product.objects.create(
        sku="SP-2", name="Bút", unit="Chiếc", unit_price=Decimal("200"), default_tax_rate=Decimal(rate)
    )
    today = timezone.localdate().isoformat()
    data = {
        "customer": customer.pk, "issue_date": today, "item_product": [line.product.pk, second_prod.pk],
        "item_quantity": ["1", "2"], "item_unit_price": ["300", "200"],
        "item_discount_percent": ["5", "5"], "created_by_name": "Giả",
    }
    url = reverse("billing:quote_create")
    for invalid in [
        {"item_discount_percent": ["-1", "5"]},
        {"item_discount_percent": ["5", "0.001"]},
        {"item_discount_percent": ["5", "101"]},
        {"item_discount_percent": ["5", "NaN"]},
    ]:
        assert client.post(url, {**data, **invalid}).status_code == 200
    assert not Quote.objects.exists()
    assert client.post(url, data).status_code == 302
    quote = Quote.objects.get()
    assert quote.created_by_name == "test-accountant" and quote.tax_rate == Decimal(rate)
    assert quote.total_amount == 665
    assert quote.tax_amount == {"0": 0, "5": 32, "8": 49, "10": 60}[rate]
    transition_quote_status(quote, Quote.Status.SENT)
    client.post(reverse("billing:quote_convert_to_invoice", args=[quote.pk]))
    invoice = Invoice.objects.get()
    assert invoice.created_by_name == "test-accountant"
    assert invoice.tax_rate == quote.tax_rate and invoice.discount_percent == quote.discount_percent
    issue_invoice(invoice, draft_updated_at=invoice.updated_at)
    client.post(reverse("billing:invoice_add_payment", args=[invoice.pk]), {
        "payment_date": today, "request_id": str(uuid4()), "method": "CASH",
        "amount": "1", "collected_by_name": "Giả",
    })
    assert invoice.payments.get().collected_by_name == "test-accountant"


def test_long_pdf_repeats_disclaimer_and_table_heading(client, sale):
    customer, line = sale
    invoice = create_invoice(customer=customer, items_data=[line] * 52)
    response = client.get(reverse("billing:invoice_pdf", args=[invoice.pk]))
    pages = [page.extract_text() for page in PdfReader(BytesIO(response.content)).pages]
    assert len(pages) > 1
    assert sum(page.count("Sổ tay") for page in pages) == 52
    for page in pages:
        assert "Chứng từ nội bộ, không thay thế hóa đơn điện tử" in page
        if "Sổ tay" in page:
            assert "Thành tiền" in page


def test_inclusive_prices_from_quote_to_final_payment(client, sale):
    customer, _ = sale
    table = Product.objects.create(
        sku="BAN", name="Bàn", unit_price=1500000, default_tax_rate=Decimal(10),
    )
    chair = Product.objects.create(
        sku="GHE", name="Ghế", unit_price=800000, default_tax_rate=Decimal(8),
    )
    data = {
        "customer": customer.pk, "issue_date": timezone.localdate().isoformat(),
        "item_product": [table.pk, chair.pk], "item_quantity": ["10", "10"],
        "item_unit_price": ["1500000", "800000"], "discount_percent": "5",
    }
    for kind in ("quote", "invoice"):
        page = client.get(reverse(f"billing:{kind}_create")).content.decode()
        assert "Tổng thanh toán (đã bao gồm thuế)" in page
        assert "tax_rate" not in page and "Thuế suất" not in page

    assert client.post(reverse("billing:quote_create"), data).status_code == 302
    quote = Quote.objects.get()
    assert quote.tax_rate is None
    assert list(quote.items.values_list("tax_rate", "line_subtotal")) == [(10, 15000000), (8, 8000000)]
    assert (quote.subtotal, quote.discount_amount, quote.total_amount) == (23000000, 1150000, 21850000)
    assert quote.tax_amount == sum(item.line_tax for item in quote.items.all())
    assert quote.net_amount + quote.tax_amount == quote.total_amount
    transition_quote_status(quote, Quote.Status.SENT)
    Product.objects.filter(pk=table.pk).update(unit_price=2000000, default_tax_rate=0)
    invoice = convert_quote_to_invoice(quote)
    edit = reverse("billing:invoice_update", args=[invoice.pk])
    assert client.post(edit, {**data, "draft_updated_at": invoice.updated_at.isoformat(), "notes": "Giao tận nơi"}).status_code == 302
    invoice.refresh_from_db()
    assert invoice.notes == "Giao tận nơi"
    assert invoice.items.get(product=table).unit_price == 1500000
    assert invoice.items.get(product=table).tax_rate == 10
    assert invoice.total_amount == 21850000
    invoice = issue_invoice(invoice, draft_updated_at=invoice.updated_at)
    record_payment(invoice=invoice, amount=Decimal(10000000))
    invoice.refresh_from_db()
    assert invoice.amount_due == 11850000
    assert invoice.get_status_display() == "Thanh toán một phần"

    words = "Hai mươi mốt triệu tám trăm năm mươi nghìn đồng"
    for kind, doc in (("quote", quote), ("invoice", invoice)):
        admin_page = client.get(reverse(f"admin:billing_{kind}_change", args=[doc.pk]))
        assert admin_page.status_code == 200
        for field in ("tax_rate", "tax_amount", "net_amount", "line_net", "line_tax"):
            assert f"field-{field}" not in admin_page.content.decode()
        preview = client.get(reverse(f"billing:{kind}_vn_words"), {"amount": "21850000"})
        assert preview.content.decode() == words
        for view in ("detail", "print", "pdf"):
            response = client.get(reverse(f"billing:{kind}_{view}", args=[doc.pk]))
            if view == "pdf":
                text = PdfReader(BytesIO(response.content)).pages[0].extract_text()
            else:
                text = response.content.decode()
            text = " ".join(text.split())
            assert words in text and "đồng chẵn" not in text
            for label in ("23.000.000", "1.150.000", "21.850.000", "Tổng thanh toán (đã bao gồm thuế)"):
                assert label in text
            for hidden in ("Thuế suất", "Tiền thuế", "Tiền trước thuế", "Thuế 8%", "Thuế 10%"):
                assert hidden not in text
            if kind == "invoice":
                assert "10.000.000" in text and "11.850.000" in text
                assert "thanh toán một phần" in text.lower()

    record_payment(invoice=invoice, amount=Decimal(11850000))
    invoice.refresh_from_db()
    assert invoice.amount_due == 0
    assert invoice.get_status_display() == "Đã thanh toán"


@pytest.mark.parametrize("percent,expected", [(0, 23000000), (100, 0)])
def test_discount_boundaries(sale, percent, expected):
    customer, line = sale
    rows = [
        replace(line, quantity=Decimal(10), unit_price=Decimal(price), discount_percent=Decimal(percent))
        for price in (1500000, 800000)
    ]
    draft = create_invoice(customer=customer, items_data=rows)
    invoice = issue_invoice(draft, draft_updated_at=draft.updated_at)
    assert invoice.amount_due == invoice.total_amount == expected
    assert invoice.status == (Invoice.Status.UNPAID if expected else Invoice.Status.PAID)


def test_inclusive_prices_preserved_on_conversion(sale):
    customer, line = sale
    quote = create_quote(customer=customer, items_data=[line, line])
    draft = convert_quote_to_invoice(transition_quote_status(quote, Quote.Status.SENT))
    assert draft.total_amount == quote.total_amount
    assert list(draft.items.values_list("unit_price", "line_total")) == list(
        quote.items.values_list("unit_price", "line_total")
    )


def test_editing_draft_uses_inclusive_prices(sale):
    customer, line = sale
    draft = create_invoice(customer=customer, items_data=[line, line])
    updated = update_invoice(draft, customer=customer, items_data=[line, line])
    assert updated.total_amount == draft.total_amount


def test_per_line_discount_flow_from_quote_to_invoice_pdf(client, sale):
    customer, _ = sale
    p1 = Product.objects.create(
        sku="CK-01", name="Mặt hàng 1", unit="Cái",
        unit_price=Decimal("12285700"), default_discount_percent=Decimal("5.04"),
    )
    p2 = Product.objects.create(
        sku="CK-02", name="Mặt hàng 2", unit="Cái",
        unit_price=Decimal("4214300"), default_discount_percent=Decimal("7.35"),
    )

    create_page = client.get(reverse("billing:quote_create")).content.decode()
    assert '"default_discount_percent": "5.04"' in create_page
    assert '"default_discount_percent": "7.35"' in create_page

    resp = client.post(reverse("billing:quote_create"), {
        "customer": customer.pk,
        "issue_date": timezone.localdate().isoformat(),
        "item_product": [p1.pk, p2.pk],
        "item_quantity": ["1", "1"],
        "item_unit_price": ["12285700", "4214300"],
        "item_discount_percent": ["5.04", "7.35"],
    })
    assert resp.status_code == 302
    quote = Quote.objects.get()
    assert quote.discount_percent == Decimal("5.63")
    assert quote.discount_amount == Decimal("928950")
    assert quote.total_amount == Decimal("15571050")

    transition_quote_status(quote, Quote.Status.SENT)
    invoice = convert_quote_to_invoice(quote)
    assert invoice.discount_percent == Decimal("5.63")
    assert invoice.discount_amount == Decimal("928950")
    assert invoice.total_amount == Decimal("15571050")

    for kind, doc in (("quote", quote), ("invoice", invoice)):
        detail_html = client.get(reverse(f"billing:{kind}_detail", args=[doc.pk])).content.decode()
        assert "5.63%" in detail_html
        assert "928.950" in detail_html
        assert "5.04%" in detail_html and "7.35%" in detail_html

        pdf_resp = client.get(reverse(f"billing:{kind}_pdf", args=[doc.pk]))
        pdf_text = " ".join(PdfReader(BytesIO(pdf_resp.content)).pages[0].extract_text().split())
        assert "Chiết khấu (5.63%)" in pdf_text
        assert "928.950" in pdf_text
        assert "15.571.050" in pdf_text


def test_quote_locks_listed_unit_price_across_ui_post_and_services(client, sale):
    customer, _ = sale
    p1 = Product.objects.create(
        sku="LOCK-1", name="Hàng A", unit="Cái",
        unit_price=Decimal("1000000"), default_discount_percent=Decimal("5.00"),
    )
    p2 = Product.objects.create(
        sku="LOCK-2", name="Hàng B", unit="Cái",
        unit_price=Decimal("2000000"), default_discount_percent=Decimal("10.00"),
    )

    quote_page = client.get(reverse("billing:quote_create"))
    assert quote_page.context["editor_settings"]["priceLocked"] is True
    assert ':readonly="locked || priceLocked"' in quote_page.content.decode()

    invoice_page = client.get(reverse("billing:invoice_create"))
    assert invoice_page.context["editor_settings"]["priceLocked"] is False

    # Chặn sửa đơn giá khi tạo báo giá qua POST
    bad_create = client.post(reverse("billing:quote_create"), {
        "customer": customer.pk,
        "issue_date": timezone.localdate().isoformat(),
        "item_product": [p1.pk],
        "item_quantity": ["1"],
        "item_unit_price": ["900000"],
        "item_discount_percent": ["5"],
    })
    assert bad_create.status_code == 200
    assert "Đơn giá báo giá là giá niêm yết, không thể thay đổi." in bad_create.content.decode()
    assert not Quote.objects.exists()

    # Tạo báo giá đúng giá niêm yết -> cho phép sửa chiết khấu & giữ snapshot đơn giá nếu giá danh mục đổi
    quote = create_quote(
        customer=customer,
        items_data=[DocumentLineInput(p1, Decimal("1"), p1.unit_price, Decimal("5.00"))],
    )
    p1.unit_price = Decimal("1500000")
    p1.save(update_fields=["unit_price"])

    quote_item = quote.items.get()
    # Thử sửa đơn giá dòng cũ -> bị chặn
    bad_edit = client.post(reverse("billing:quote_update", args=[quote.pk]), {
        "draft_updated_at": quote.updated_at.isoformat(),
        "customer": customer.pk,
        "issue_date": quote.issue_date.isoformat(),
        "item_id": [quote_item.pk],
        "item_product": [p1.pk],
        "item_quantity": ["1"],
        "item_unit_price": ["1500000"],
        "item_discount_percent": ["12"],
    })
    assert bad_edit.status_code == 200
    assert "Đơn giá báo giá là giá niêm yết, không thể thay đổi." in bad_edit.content.decode()

    # Sửa chiết khấu dòng cũ (giữ nguyên đơn giá snapshot 1.000.000) + thêm dòng mới dùng giá niêm yết mới của p2
    good_edit = client.post(reverse("billing:quote_update", args=[quote.pk]), {
        "draft_updated_at": quote.updated_at.isoformat(),
        "customer": customer.pk,
        "issue_date": quote.issue_date.isoformat(),
        "item_id": [quote_item.pk, ""],
        "item_product": [p1.pk, p2.pk],
        "item_quantity": ["1", "1"],
        "item_unit_price": ["1000000", "2000000"],
        "item_discount_percent": ["12", "10"],
    })
    assert good_edit.status_code == 302
    quote.refresh_from_db()
    items = list(quote.items.order_by("line_order"))
    assert [(i.unit_price, i.discount_percent) for i in items] == [
        (Decimal("1000000"), Decimal("12.00")),
        (Decimal("2000000"), Decimal("10.00")),
    ]
    assert quote.discount_percent == Decimal("10.67")
