import html
from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils.html import strip_tags
from pypdf import PdfReader

from billing import pdf as pdf_module
from billing.models import Invoice, Payment, Quote
from billing.services import (
    DocumentLineInput,
    convert_quote_to_invoice,
    create_invoice,
    create_quote,
    issue_invoice,
    record_payment,
    transition_quote_status,
)
from catalog.models import Customer, Product


@pytest.mark.django_db
class TestCombinedHTMXFilters:
    def test_quote_invoice_and_payment_combined_filters_htmx(self, client):
        call_command("seed_data")
        c1 = Customer.objects.get(code="KH-0001")
        c2 = Customer.objects.get(code="KH-0002")
        p1 = Product.objects.create(
            sku="SP-FLT",
            name="Gói Lọc Dữ Liệu",
            unit="Gói",
            unit_price=Decimal("10000000"),
            default_tax_rate=Decimal("0.00"),
        )

        q1 = create_quote(
            customer=c1,
            issue_date=date(2026, 11, 10),
            items_data=[
                DocumentLineInput(
                    product=p1,
                    quantity=Decimal("1"),
                    unit_price=p1.unit_price,
                    tax_rate=Decimal("0.00"),
                )
            ],
        )
        q2 = create_quote(
            customer=c2,
            issue_date=date(2026, 12, 5),
            items_data=[
                DocumentLineInput(
                    product=p1,
                    quantity=Decimal("2"),
                    unit_price=p1.unit_price,
                    tax_rate=Decimal("0.00"),
                )
            ],
        )
        transition_quote_status(q2, Quote.Status.SENT)

        # Lọc Báo giá kết hợp theo customer + status + khoảng ngày qua HTMX
        q_resp = client.get(
            reverse("billing:quote_list"),
            {
                "customer": str(c2.pk),
                "status": Quote.Status.SENT,
                "issue_date_from": "2026-12-01",
                "issue_date_to": "2026-12-31",
            },
            HTTP_HX_REQUEST="true",
        )
        assert q_resp.status_code == 200
        q_html = q_resp.content.decode("utf-8")
        assert q2.code in q_html
        assert q1.code not in q_html
        assert "<html" not in q_html

        # Tạo 2 hóa đơn & thanh toán
        inv1 = create_invoice(
            customer=c1,
            issue_date=date(2026, 11, 15),
            items_data=[
                DocumentLineInput(
                    product=p1,
                    quantity=Decimal("1"),
                    unit_price=Decimal("5000000"),
                    tax_rate=Decimal("0.00"),
                )
            ],
        )
        inv1 = issue_invoice(inv1, draft_updated_at=inv1.updated_at)
        cash_payment = record_payment(
            invoice=inv1,
            amount=Decimal("2000000"),
            payment_date=date(2026, 11, 20),
            method=Payment.Method.CASH,
        )

        inv2 = convert_quote_to_invoice(q2, issue_date=date(2026, 12, 6))
        inv2 = issue_invoice(inv2, draft_updated_at=inv2.updated_at)
        record_payment(
            invoice=inv2,
            amount=Decimal("20000000"),
            payment_date=date(2026, 12, 7),
            method=Payment.Method.BANK_TRANSFER,
            bank_transaction_code="UNC-DEC-01",
        )

        # Lọc Hóa đơn kết hợp theo customer + status + ngày qua HTMX
        inv_resp = client.get(
            reverse("billing:invoice_list"),
            {
                "customer": str(c2.pk),
                "status": "PAID",
                "issue_date_from": "2026-12-01",
                "issue_date_to": "2026-12-10",
            },
            HTTP_HX_REQUEST="true",
        )
        assert inv_resp.status_code == 200
        inv_html = inv_resp.content.decode("utf-8")
        assert inv2.code in inv_html
        assert inv1.code not in inv_html
        assert "<html" not in inv_html

        # Lọc Thanh toán kết hợp theo customer + method + khoảng ngày qua HTMX
        pay_resp = client.get(
            reverse("billing:payment_list"),
            {
                "customer": str(c1.pk),
                "method": Payment.Method.CASH,
                "payment_date_from": "2026-11-01",
                "payment_date_to": "2026-11-30",
            },
            HTTP_HX_REQUEST="true",
        )
        assert pay_resp.status_code == 200
        pay_html = pay_resp.content.decode("utf-8")
        assert cash_payment.receipt_number in pay_html
        assert "UNC-DEC-01" not in pay_html
        assert "<html" not in pay_html


@pytest.mark.django_db
class TestPDFExportAndPrintPreview:
    def test_quote_pdf_and_print_preview_vietnamese_unicode(self, client):
        call_command("seed_data")
        customer = Customer.objects.get(code="KH-0001")
        p1 = Product.objects.get(sku="SP-001")
        p2 = Product.objects.get(sku="SP-005")

        quote = create_quote(
            customer=customer,
            issue_date=date(2026, 12, 7),
            valid_until=date(2026, 12, 25),
            notes="Báo giá thiết bị và dịch vụ bảo trì.",
            items_data=[
                DocumentLineInput(
                    product=p1,
                    quantity=Decimal("1"),
                    unit_price=Decimal("18000000"),
                    discount_percent=Decimal("5.00"),
                    tax_rate=Decimal("8.00"),
                ),
                DocumentLineInput(
                    product=p2,
                    quantity=Decimal("2"),
                    unit_price=Decimal("4000000"),
                    discount_percent=Decimal("5.00"),
                    tax_rate=Decimal("8.00"),
                ),
            ],
        )

        # Kiểm tra trang xem trước bản in A4
        print_resp = client.get(reverse("billing:quote_print", args=[quote.pk]))
        assert print_resp.status_code == 200
        print_html = html.unescape(print_resp.content.decode("utf-8"))
        assert "BẢNG BÁO GIÁ" in print_html
        assert quote.code in print_html
        assert customer.name in print_html
        assert "Số tiền viết bằng chữ" in print_html
        assert "Hai mươi tư triệu bảy trăm nghìn đồng" in print_html
        assert "NGƯỜI MUA HÀNG" in print_html

        # Kiểm tra xuất file PDF thực tế
        pdf_resp = client.get(reverse("billing:quote_pdf", args=[quote.pk]))
        assert pdf_resp.status_code == 200
        assert pdf_resp["Content-Type"] == "application/pdf"
        assert f"{quote.code}.pdf" in pdf_resp["Content-Disposition"]
        assert pdf_resp.content.startswith(b"%PDF-")

        # Đọc nội dung văn bản trong PDF để chắc chắn tiếng Việt Unicode được render
        reader = PdfReader(BytesIO(pdf_resp.content))
        pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        assert quote.code in pdf_text
        assert "ĐỨC ANH" in " ".join(pdf_text.split())
        for text in (strip_tags(print_html.split("<body>")[1]), pdf_text):
            text = " ".join(text.split())
            assert "Hai mươi tư triệu bảy trăm nghìn đồng" in text
            assert "Tổng thanh toán (đã bao gồm thuế)" in text
            assert "24.700.000" in text
            for forbidden in ("Thuế suất", "Tiền thuế", "Tiền trước thuế", "8%"):
                assert forbidden not in text

    def test_invoice_exports_internal_sales_slip_with_inclusive_prices(self, client, monkeypatch):
        call_command("seed_data")
        customer = Customer.objects.get(code="KH-0002")
        p1 = Product.objects.get(sku="SP-001")
        p2 = Product.objects.get(sku="SP-005")

        create_response = client.post(reverse("billing:invoice_create"), {
            "customer": customer.pk,
            "issue_date": "2026-12-07",
            "due_date": "2026-12-20",
            "agreed_payment_method": Payment.Method.BANK_TRANSFER,
            "notes": "Theo Hợp đồng HD-2026-15\nThanh toán thành hai đợt.",
            "item_product": [p1.pk, p2.pk],
            "item_quantity": ["1", "1"],
            "item_unit_price": ["18000000", "4000000"],
            "discount_percent": "5",
        })
        assert create_response.status_code == 302
        invoice = Invoice.objects.get(customer=customer)
        assert invoice.agreed_payment_method == Payment.Method.BANK_TRANSFER
        assert invoice.internal_number is None
        draft_print = client.get(reverse("billing:invoice_print", args=[invoice.pk]))
        assert "BẢN NHÁP" in draft_print.content.decode()
        assert "Còn nợ" not in draft_print.content.decode()
        assert "chuyển khoản" in draft_print.content.decode()

        invoice = issue_invoice(invoice, draft_updated_at=invoice.updated_at)
        record_payment(
            invoice=invoice,
            amount=Decimal("8000000"),
            payment_date=date(2026, 12, 7),
            method=Payment.Method.BANK_TRANSFER,
            bank_transaction_code="UNC-PDF-01",
            notes="Thanh toán đợt 1",
        )
        record_payment(
            invoice=invoice,
            amount=Decimal("2100000"),
            payment_date=date(2026, 12, 8),
            method=Payment.Method.CASH,
        )

        print_resp = client.get(reverse("billing:invoice_print", args=[invoice.pk]))
        assert print_resp.status_code == 200
        print_html = print_resp.content.decode()
        assert "Theo Hợp đồng HD-2026-15<br>Thanh toán thành hai đợt." in print_html

        pdf_resp = client.get(reverse("billing:invoice_pdf", args=[invoice.pk]))
        assert pdf_resp.status_code == 200
        assert pdf_resp["Content-Type"] == "application/pdf"
        assert f"{invoice.code}.pdf" in pdf_resp["Content-Disposition"]
        assert pdf_resp.content.startswith(b"%PDF-")

        reader = PdfReader(BytesIO(pdf_resp.content))
        pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        for text in (strip_tags(print_html.split("<body>")[1]), pdf_text):
            text = " ".join(text.split())
            for expected in (
                "PHIẾU BÁN HÀNG", "CHỨNG TỪ NỘI BỘ", "07/12/2026", invoice.code,
                "test-accountant", customer.phone, "Chiết khấu (5%)", "1.100.000",
                "Tổng thanh toán (đã bao gồm thuế)", "20.900.000", "Số tiền viết bằng chữ",
                "Hai mươi triệu chín trăm nghìn đồng",
                "Đã thu", "10.100.000", "Còn nợ", "10.800.000",
                "Chứng từ nội bộ, không thay thế hóa đơn điện tử",
            ):
                assert expected in text
            for forbidden in ("Tiền trước thuế", "Thuế suất", "Tiền thuế", "8%", "1.672.000",
                              "0001234", "HÓA ĐƠN BÁN HÀNG", "HÓA ĐƠN GIÁ TRỊ GIA TĂNG", "Mã số thuế",
                              "Chữ ký số", "Mã của cơ quan thuế", "UNC-PDF-01", "UNC-PDF-02"):
                assert forbidden not in text

        monkeypatch.setattr(
            pdf_module, "render_html_to_pdf_bytes", lambda html: (None, "print_fallback")
        )
        fallback = client.get(reverse("billing:invoice_pdf", args=[invoice.pk]))
        assert fallback["X-PDF-Engine"] == "print_fallback"
        assert fallback.content == print_resp.content

    def test_pdf_fallback_to_print_html_when_no_pdf_engine(self, client, monkeypatch):
        call_command("seed_data")
        customer = Customer.objects.get(code="KH-0001")
        p1 = Product.objects.get(sku="SP-001")
        quote = create_quote(
            customer=customer,
            items_data=[
                DocumentLineInput(
                    product=p1,
                    quantity=Decimal("1"),
                    unit_price=p1.unit_price,
                    tax_rate=Decimal("0.00"),
                )
            ],
        )

        monkeypatch.setattr(
            pdf_module,
            "render_html_to_pdf_bytes",
            lambda html: (None, "print_fallback"),
        )
        resp = client.get(reverse("billing:quote_pdf", args=[quote.pk]))
        assert resp.status_code == 200
        assert resp["X-PDF-Engine"] == "print_fallback"
        assert "text/html" in resp["Content-Type"]
        assert "window.print()" in resp.content.decode("utf-8")
