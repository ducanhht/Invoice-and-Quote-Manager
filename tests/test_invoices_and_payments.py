from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from billing.models import Invoice, Payment, Quote
from billing.services import (
    DocumentLineInput,
    cancel_invoice,
    convert_quote_to_invoice,
    create_invoice,
    create_quote,
    delete_invoice,
    get_dashboard_summary,
    issue_invoice,
    record_payment,
    transition_quote_status,
    update_invoice,
)
from catalog.models import Customer, Product


@pytest.mark.django_db
class TestInvoiceConversionAndLifecycle:
    def test_convert_quote_to_invoice_once_and_lock_quote(self):
        customer = Customer.objects.create(
            code="KH-INV1",
            name="Công ty Chuyển Đổi",
            tax_code="0315556667",
        )
        product = Product.objects.create(
            sku="SP-INV1",
            name="Bản quyền phần mềm",
            unit="Gói",
            unit_price=Decimal("10000000"),
            default_tax_rate=Decimal("10.00"),
        )
        quote = create_quote(
            customer=customer,
            issue_date=date(2026, 11, 27),
            items_data=[
                DocumentLineInput(
                    product=product,
                    quantity=Decimal("2"),
                    unit_price=Decimal("10000000"),
                    discount_percent=Decimal("10.00"),
                    tax_rate=Decimal("10.00"),
                )
            ],
        )

        # Báo giá ở DRAFT chưa được phép chuyển
        with pytest.raises(ValidationError):
            convert_quote_to_invoice(quote)

        transition_quote_status(quote, Quote.Status.SENT)
        invoice = convert_quote_to_invoice(quote, issue_date=date(2026, 11, 27))

        quote.refresh_from_db()
        assert quote.status == Quote.Status.CONVERTED
        assert invoice.code == "HD-2026-0001"
        assert invoice.source_quote == quote
        assert invoice.status == Invoice.Status.DRAFT
        assert invoice.amount_paid == Decimal("0")
        assert invoice.amount_due == Decimal("0")
        # 20.000.000 - 2.000.000 = 18.000.000
        assert invoice.total_amount == Decimal("18000000")
        assert invoice.items.count() == 1

        # Chống chuyển đổi trùng lần 2
        with pytest.raises(ValidationError):
            convert_quote_to_invoice(quote)

    def test_invoice_issue_locks_editing_and_sets_amount_due(self):
        customer = Customer.objects.create(code="KH-INV2", name="Công ty Phát Hành")
        product = Product.objects.create(
            sku="SP-INV2",
            name="Dịch vụ Bảo trì",
            unit="Tháng",
            unit_price=Decimal("4000000"),
            default_tax_rate=Decimal("8.00"),
        )
        invoice = create_invoice(
            customer=customer,
            issue_date=timezone.localdate() + timedelta(days=1),
            items_data=[
                DocumentLineInput(
                    product=product,
                    quantity=Decimal("1"),
                    unit_price=Decimal("4000000"),
                    tax_rate=Decimal("8.00"),
                )
            ],
        )
        assert invoice.status == Invoice.Status.DRAFT
        assert invoice.amount_due == Decimal("0")
        future_draft_revision = invoice.updated_at
        with pytest.raises(ValidationError, match="Ngày lập phiếu không được ở tương lai"):
            issue_invoice(invoice, draft_updated_at=future_draft_revision)

        # Sửa khi còn DRAFT được phép
        invoice = update_invoice(
            invoice,
            customer=customer,
            issue_date=timezone.localdate(),
            items_data=[
                DocumentLineInput(
                    product=product,
                    quantity=Decimal("2"),
                    unit_price=Decimal("4000000"),
                    tax_rate=Decimal("8.00"),
                )
            ],
        )
        assert invoice.total_amount == Decimal("8000000")
        with pytest.raises(ValidationError, match="Bản nháp đã thay đổi"):
            issue_invoice(invoice, draft_updated_at=future_draft_revision)
        invoice.refresh_from_db()
        assert invoice.status == Invoice.Status.DRAFT

        # Phát hành DRAFT -> UNPAID
        issued = issue_invoice(invoice, draft_updated_at=invoice.updated_at)
        assert issued.status == Invoice.Status.UNPAID
        assert issued.issued_at is not None
        assert issued.amount_paid == Decimal("0")
        assert issued.amount_due == Decimal("8000000")

        # Khóa cứng sửa & xóa sau khi phát hành
        with pytest.raises(ValidationError):
            update_invoice(
                issued,
                customer=customer,
                items_data=[DocumentLineInput(product=product, quantity=Decimal("1"), unit_price=Decimal("1000"))],
            )
        with pytest.raises(ValidationError):
            delete_invoice(issued)

        # Hủy khi UNPAID (chưa thu đồng nào) được phép
        cancelled = cancel_invoice(issued, reason="Sai khách hàng")
        assert cancelled.status == Invoice.Status.CANCELLED
        assert cancelled.amount_due == Decimal("0")

    def test_delete_converted_draft_invoice_restores_quote_to_sent(self):
        customer = Customer.objects.create(code="KH-RESTORE", name="Công ty Khôi Phục")
        product = Product.objects.create(
            sku="SP-RESTORE",
            name="Dịch vụ Khôi phục",
            unit="Gói",
            unit_price=Decimal("2000000"),
            default_tax_rate=Decimal("10.00"),
        )
        quote = create_quote(
            customer=customer,
            items_data=[
                DocumentLineInput(
                    product=product,
                    quantity=Decimal("1"),
                    unit_price=Decimal("2000000"),
                    tax_rate=Decimal("10.00"),
                )
            ],
        )
        transition_quote_status(quote, Quote.Status.SENT)
        invoice = convert_quote_to_invoice(quote)
        quote.refresh_from_db()
        assert quote.status == Quote.Status.CONVERTED

        delete_invoice(invoice)
        quote.refresh_from_db()
        assert quote.status == Quote.Status.SENT

        # Cho phép chuyển đổi lại sau khi đã xóa hóa đơn nháp
        new_invoice = convert_quote_to_invoice(quote)
        assert new_invoice.source_quote == quote

    def test_issue_zero_total_invoice_marks_paid_immediately(self):
        customer = Customer.objects.create(code="KH-ZERO", name="Công ty 0 Đồng")
        product = Product.objects.create(
            sku="SP-ZERO",
            name="Hỗ trợ miễn phí",
            unit="Gói",
            unit_price=Decimal("0"),
            default_tax_rate=Decimal("0.00"),
        )
        invoice = create_invoice(
            customer=customer,
            issue_date=date(2026, 11, 1),
            due_date=date(2026, 11, 10),
            items_data=[
                DocumentLineInput(
                    product=product,
                    quantity=Decimal("1"),
                    unit_price=Decimal("0"),
                    tax_rate=Decimal("0.00"),
                )
            ],
        )
        issued = issue_invoice(invoice, draft_updated_at=invoice.updated_at)
        assert issued.status == Invoice.Status.PAID
        assert issued.amount_paid == Decimal("0")
        assert issued.amount_due == Decimal("0")
        assert issued.is_overdue is False


@pytest.mark.django_db
class TestPaymentsAndDashboard:
    def test_partial_and_full_payments_and_edge_cases(self):
        customer = Customer.objects.create(code="KH-PAY1", name="Công ty Công Nợ")
        product = Product.objects.create(
            sku="SP-PAY1",
            name="Tư vấn ERP",
            unit="Gói",
            unit_price=Decimal("10000000"),
            default_tax_rate=Decimal("10.00"),
        )
        invoice = create_invoice(
            customer=customer,
            due_date=timezone.localdate() + timedelta(days=7),
            items_data=[
                DocumentLineInput(
                    product=product,
                    quantity=Decimal("1"),
                    unit_price=Decimal("10000000"),
                    tax_rate=Decimal("10.00"),
                )
            ],
        )

        # Chưa phát hành -> không được thu tiền
        with pytest.raises(ValidationError):
            record_payment(invoice=invoice, amount=Decimal("1000000"))

        invoice = issue_invoice(invoice, draft_updated_at=invoice.updated_at)
        assert invoice.total_amount == Decimal("10000000")

        # Chặn float, <= 0, và > amount_due
        with pytest.raises(TypeError):
            record_payment(invoice=invoice, amount=1000000.0)  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            record_payment(invoice=invoice, amount=Decimal("0"))
        with pytest.raises(ValidationError):
            record_payment(invoice=invoice, amount=Decimal("-50000"))
        with pytest.raises(ValidationError):
            record_payment(invoice=invoice, amount=Decimal("10000001"))
        with pytest.raises(ValidationError, match="phải là số nguyên"):
            record_payment(invoice=invoice, amount=Decimal("1000.5"))
        with pytest.raises(ValidationError, match="Ngày thu thực tế"):
            record_payment(
                invoice=invoice,
                amount=Decimal("1000"),
                payment_date=timezone.localdate() + timedelta(days=1),
            )
        assert not invoice.payments.exists()

        # Đợt 1: Thu 4.000.000 -> PARTIAL
        p1 = record_payment(
            invoice=invoice,
            amount=Decimal("4000000"),
            method=Payment.Method.BANK_TRANSFER,
            bank_transaction_code="UNC-001",
        )
        invoice.refresh_from_db()
        assert p1.amount == Decimal("4000000")
        assert invoice.status == Invoice.Status.PARTIAL
        assert invoice.amount_paid == Decimal("4000000")
        assert invoice.amount_due == Decimal("6000000")

        # Đã thu tiền -> không được hủy hóa đơn
        with pytest.raises(ValidationError):
            cancel_invoice(invoice)

        # Đợt 2: Thu quá số nợ còn lại (6.000.001) -> chặn
        with pytest.raises(ValidationError):
            record_payment(invoice=invoice, amount=Decimal("6000001"))

        # Đợt 2: Thu đúng 6.000.000 -> PAID
        record_payment(
            invoice=invoice,
            amount=Decimal("6000000"),
            method=Payment.Method.CASH,
        )
        invoice.refresh_from_db()
        assert invoice.status == Invoice.Status.PAID
        assert invoice.amount_paid == Decimal("10000000")
        assert invoice.amount_due == Decimal("0")

        # Đã PAID -> không cho thu thêm
        with pytest.raises(ValidationError):
            record_payment(invoice=invoice, amount=Decimal("1"))

    def test_dashboard_kpi_summary_excludes_draft_and_cancelled(self):
        today = timezone.localdate()
        customer = Customer.objects.create(code="KH-KPI", name="Công ty KPI")
        product = Product.objects.create(
            sku="SP-KPI",
            name="Dịch vụ KPI",
            unit="Gói",
            unit_price=Decimal("5000000"),
            default_tax_rate=Decimal("0.00"),
        )

        # HĐ 1: DRAFT (không tính vào doanh thu)
        create_invoice(
            customer=customer,
            items_data=[DocumentLineInput(product=product, quantity=Decimal("1"), unit_price=Decimal("5000000"), tax_rate=Decimal("0.00"))],
        )

        # HĐ 2: UNPAID quá hạn (5.000.000)
        inv2 = create_invoice(
            customer=customer,
            issue_date=today - timedelta(days=10),
            due_date=today - timedelta(days=2),
            items_data=[DocumentLineInput(product=product, quantity=Decimal("1"), unit_price=Decimal("5000000"), tax_rate=Decimal("0.00"))],
        )
        issue_invoice(inv2, draft_updated_at=inv2.updated_at)

        # HĐ 3: PARTIAL (10.000.000, thu 3.000.000, còn nợ 7.000.000)
        inv3 = create_invoice(
            customer=customer,
            issue_date=today,
            due_date=today + timedelta(days=5),
            items_data=[DocumentLineInput(product=product, quantity=Decimal("2"), unit_price=Decimal("5000000"), tax_rate=Decimal("0.00"))],
        )
        issue_invoice(inv3, draft_updated_at=inv3.updated_at)
        record_payment(invoice=inv3, amount=Decimal("3000000"))

        summary = get_dashboard_summary()
        assert summary["total_invoiced_revenue"] == Decimal("15000000")
        assert summary["total_collected"] == Decimal("3000000")
        assert summary["total_receivable"] == Decimal("12000000")
        assert summary["unpaid_partial_count"] == 2
        assert summary["overdue_invoices_count"] == 1


    def test_internal_invoice_numbers_are_allocated_only_on_issue_and_restart_by_year(self):
        call_command("seed_data")
        customer = Customer.objects.filter(is_active=True).first()
        product = Product.objects.get(sku="SP-001")
        line = DocumentLineInput(product=product, quantity=Decimal("1"), unit_price=Decimal("1000"))

        issued = []
        for issue_date in (date(2025, 11, 10), date(2025, 12, 10), date(2026, 1, 1)):
            draft = create_invoice(customer=customer, items_data=[line], issue_date=issue_date)
            cancelled_draft = create_invoice(
                customer=customer, items_data=[line], issue_date=issue_date,
            )
            assert draft.internal_number is None
            with pytest.raises(ValidationError):
                cancel_invoice(cancelled_draft, reason="Nháp")
            delete_invoice(cancelled_draft)
            issued.append(issue_invoice(draft, draft_updated_at=draft.updated_at))
        assert [invoice.internal_number for invoice in issued] == [1, 2, 1]
        with pytest.raises(ValidationError):
            issue_invoice(issued[0], draft_updated_at=issued[0].updated_at)
        issued[0].refresh_from_db()
        assert issued[0].internal_number == 1


@pytest.mark.django_db
class TestInvoiceAndPaymentViews:
    def test_end_to_end_quote_to_invoice_issue_and_payment_views(self, client):
        call_command("seed_data")
        customer = Customer.objects.filter(is_active=True).first()
        p1 = Product.objects.create(
            sku="SP-E2E",
            name="Gói Dịch vụ E2E",
            unit="Gói",
            unit_price=Decimal("10000000"),
            default_tax_rate=Decimal("0.00"),
        )

        # 1. Tạo & gửi Báo giá
        quote = create_quote(
            customer=customer,
            items_data=[
                DocumentLineInput(
                    product=p1,
                    quantity=Decimal("1"),
                    unit_price=Decimal("10000000"),
                    tax_rate=Decimal("0.00"),
                )
            ],
        )
        transition_quote_status(quote, Quote.Status.SENT)

        # 2. Chuyển Báo giá -> Hóa đơn qua POST
        conv_resp = client.post(
            reverse("billing:quote_convert_to_invoice", args=[quote.pk])
        )
        assert conv_resp.status_code == 302
        invoice = Invoice.objects.get(source_quote=quote)

        issue_url = reverse("billing:invoice_issue", args=[invoice.pk])
        invoice_url = reverse("billing:invoice_detail", args=[invoice.pk])
        assert client.post(issue_url).status_code == 302
        invoice.refresh_from_db()
        assert invoice.status == Invoice.Status.DRAFT

        detail = client.get(invoice_url).content.decode("utf-8")
        revision = invoice.updated_at.isoformat()
        assert f'data-draft-updated-at="{revision}"' in detail
        issue_resp = client.post(issue_url, {"draft_updated_at": revision})
        assert issue_resp.status_code == 302
        invoice.refresh_from_db()
        assert invoice.status == Invoice.Status.UNPAID
        assert invoice.issued_at is not None
        assert client.get(invoice_url).context["payment_form"]["amount"].value() is None

        payment_url = reverse("billing:invoice_add_payment", args=[invoice.pk])
        payment_data = {
            "request_id": str(uuid4()),
            "payment_date": (invoice.issue_date - timedelta(days=1)).isoformat(),
            "amount": "2000000",
            "method": Payment.Method.BANK_TRANSFER,
            "bank_transaction_code": "UNC-TEST-01",
            "notes": "Thanh toán đợt 1",
        }
        pay_resp = client.post(
            payment_url, payment_data,
        )
        assert pay_resp.status_code == 302
        invoice.refresh_from_db()
        assert invoice.status == Invoice.Status.PARTIAL
        assert invoice.total_amount == Decimal("10000000")
        assert invoice.amount_paid == Decimal("2000000")
        assert invoice.amount_due == Decimal("8000000")
        assert invoice.payments.get().payment_date < invoice.issue_date

        # 5. HTMX filter danh sách Hóa đơn
        htmx_resp = client.get(
            reverse("billing:invoice_list"),
            {"q": invoice.code, "status": "PARTIAL"},
            HTTP_HX_REQUEST="true",
        )
        assert htmx_resp.status_code == 200
        assert invoice.code in htmx_resp.content.decode("utf-8")
        assert "<html" not in htmx_resp.content.decode("utf-8")

        # 6. Trang Thanh toán & Công nợ + Trang Dashboard
        pay_list = client.get(reverse("billing:payment_list"))
        assert pay_list.status_code == 200
        assert "UNC-TEST-01" in pay_list.content.decode("utf-8")

        home_resp = client.get(reverse("home"))
        assert home_resp.status_code == 200
        assert "10.000.000 ₫" in home_resp.content.decode("utf-8")

        payment_data.update(
            request_id=str(uuid4()),
            payment_date=timezone.localdate().isoformat(),
            amount="8000000",
            bank_transaction_code="UNC-TEST-02",
            notes="Thanh toán đợt 2",
        )
        assert client.post(payment_url, payment_data).status_code == 302
        invoice.refresh_from_db()
        assert invoice.status == Invoice.Status.PAID
        assert invoice.total_amount == invoice.amount_paid == Decimal("10000000")
        assert invoice.amount_due == Decimal("0")
        assert invoice.payments.count() == 2
        assert Invoice.objects.count() == 1

    def test_invoice_create_blocks_inactive_and_nan_and_payment_uses_prg_and_due_date_order(self, client):
        call_command("seed_data")
        customer = Customer.objects.filter(is_active=True).first()
        active_prod = Product.objects.get(sku="SP-001")
        inactive_prod = Product.objects.get(sku="SP-012")

        # Chặn sản phẩm ngừng kinh doanh và NaN trên invoice_create
        resp_inactive = client.post(
            reverse("billing:invoice_create"),
            {
                "customer": str(customer.pk),
                "issue_date": "2026-11-27",
                "item_product": [str(inactive_prod.pk)],
                "item_quantity": ["1"],
                "item_unit_price": ["1500000"],
                "discount_percent": ["0"],
                "tax_rate": ["10.00"],
            },
        )
        assert resp_inactive.status_code == 200
        assert Invoice.objects.count() == 0
        assert "ngừng kinh doanh" in resp_inactive.content.decode("utf-8")

        resp_nan = client.post(
            reverse("billing:invoice_create"),
            {
                "customer": str(customer.pk),
                "issue_date": "2026-11-27",
                "item_product": [str(active_prod.pk)],
                "item_quantity": ["NaN"],
                "item_unit_price": ["18000000"],
                "discount_percent": ["0"],
                "tax_rate": ["0.00"],
            },
        )
        assert resp_nan.status_code == 200
        assert Invoice.objects.count() == 0
        assert "không hợp lệ" in resp_nan.content.decode("utf-8")

        # Tạo 2 hóa đơn đã phát hành: 1 cái không có due_date, 1 cái có due_date
        inv_no_due = create_invoice(
            customer=customer,
            issue_date=date(2026, 11, 20),
            due_date=None,
            items_data=[DocumentLineInput(
                product=active_prod, quantity=Decimal("1"),
                unit_price=Decimal("1000000"), tax_rate=Decimal("0.00"),
            )],
        )
        inv_no_due = issue_invoice(inv_no_due, draft_updated_at=inv_no_due.updated_at)
        inv_with_due = create_invoice(
            customer=customer,
            issue_date=date(2026, 11, 20),
            due_date=date(2026, 11, 25),
            items_data=[DocumentLineInput(
                product=active_prod, quantity=Decimal("1"),
                unit_price=Decimal("2000000"), tax_rate=Decimal("0.00"),
            )],
        )
        inv_with_due = issue_invoice(inv_with_due, draft_updated_at=inv_with_due.updated_at)

        # Kiểm tra payment_list xếp hóa đơn có due_date lên trước hóa đơn due_date=None
        pay_list_resp = client.get(reverse("billing:payment_list"))
        assert pay_list_resp.status_code == 200
        open_invoices = list(pay_list_resp.context["open_invoices"])
        assert open_invoices.index(inv_with_due) < open_invoices.index(inv_no_due)

        # Kiểm tra PRG khi thanh toán vượt công nợ (redirect 302 thay vì render tại /payments/add/)
        bad_pay_resp = client.post(
            reverse("billing:invoice_add_payment", args=[inv_with_due.pk]),
            {
                "request_id": str(uuid4()),                "payment_date": "2026-11-27",
                "amount": "9999999",
                "method": Payment.Method.BANK_TRANSFER,
                "bank_transaction_code": "ERR-01",
            },
        )
        assert bad_pay_resp.status_code == 302
        assert bad_pay_resp.url == reverse("billing:invoice_detail", args=[inv_with_due.pk])

        detail_after_err = client.get(bad_pay_resp.url)
        assert detail_after_err.status_code == 200
        detail_html = detail_after_err.content.decode("utf-8")
        assert "vượt quá công nợ còn lại" in detail_html
        assert "ERR-01" in detail_html
