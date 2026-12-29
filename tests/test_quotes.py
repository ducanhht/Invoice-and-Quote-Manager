from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.urls import reverse

from billing.models import Quote
from billing.services import (
    QuoteLineInput,
    create_quote,
    delete_quote,
    transition_quote_status,
    update_quote,
)
from catalog.models import Customer, Product


@pytest.mark.django_db
class TestQuoteServices:
    def test_create_quote_totals_and_immutable_snapshots(self):
        customer = Customer.objects.create(
            code="KH-Q01",
            name="Công ty Cổ phần Sao Mai",
            tax_code="0311223344",
            address="100 Nguyễn Huệ, Q1, TP.HCM",
        )
        p1 = Product.objects.create(
            sku="SP-Q01",
            name="Phần mềm Quản lý",
            unit="Gói",
            unit_price=Decimal("9500000"),
            default_tax_rate=Decimal("0.00"),
        )
        p2 = Product.objects.create(
            sku="SP-Q02",
            name="Máy in hóa đơn",
            unit="Chiếc",
            unit_price=Decimal("1850000"),
            default_tax_rate=Decimal("8.00"),
        )

        quote = create_quote(
            customer=customer,
            issue_date=date(2026, 11, 27),
            valid_until=date(2026, 12, 15),
            notes="Thanh toán chuyển khoản",
            items_data=[
                QuoteLineInput(
                    product=p1,
                    quantity=Decimal("1.00"),
                    unit_price=Decimal("9500000"),
                    discount_percent=Decimal("5.00"),
                    tax_rate=Decimal("8.00"),
                ),
                QuoteLineInput(
                    product=p2,
                    quantity=Decimal("2.00"),
                    unit_price=Decimal("1850000"),
                    discount_percent=Decimal("5.00"),
                    tax_rate=Decimal("8.00"),
                ),
            ],
        )
        with pytest.raises(ValidationError, match="niêm yết"):
            create_quote(
                customer=customer,
                items_data=[
                    QuoteLineInput(
                        product=p1,
                        quantity=Decimal("1.00"),
                        unit_price=Decimal("9000000"),
                    )
                ],
            )

        assert quote.code == "BG-2026-0001"
        assert quote.status == Quote.Status.DRAFT

        assert quote.subtotal == Decimal("13200000")
        assert quote.discount_amount == Decimal("660000")
        assert quote.net_amount == Decimal("11611111")
        assert quote.tax_amount == Decimal("928889")
        assert quote.total_amount == Decimal("12540000")
        assert quote.net_amount + quote.tax_amount == quote.total_amount

        # Thay đổi thông tin danh mục gốc -> Báo giá cũ KHÔNG bị ảnh hưởng (Snapshot)
        customer.name = "Tên mới sau khi đổi"
        customer.tax_code = "9999999999"
        customer.save()
        p1.name = "Tên SP mới"
        p1.unit_price = Decimal("99000000")
        p1.save()

        quote.refresh_from_db()
        first_item = quote.items.order_by("line_order").first()
        assert quote.customer_name_snapshot == "Công ty Cổ phần Sao Mai"
        assert quote.customer_tax_code_snapshot == "0311223344"
        assert first_item.product_name_snapshot == "Phần mềm Quản lý"
        assert first_item.unit_price == Decimal("9500000")
        assert quote.total_amount == Decimal("12540000")

    def test_create_quote_requires_items_and_valid_dates(self):
        customer = Customer.objects.create(code="KH-Q02", name="Công ty B")
        product = Product.objects.create(
            sku="SP-Q03",
            name="Dịch vụ",
            unit="Giờ",
            unit_price=Decimal("500000"),
            default_tax_rate=Decimal("10.00"),
        )
        with pytest.raises(ValidationError):
            create_quote(customer=customer, items_data=[])

        with pytest.raises(ValidationError):
            create_quote(
                customer=customer,
                issue_date=date(2026, 11, 27),
                valid_until=date(2026, 11, 20),
                items_data=[QuoteLineInput(product=product, quantity=Decimal("1"), unit_price=Decimal("500000"))],
            )

    def test_quote_state_machine_update_and_delete_rules(self):
        customer = Customer.objects.create(code="KH-Q03", name="Công ty C")
        product = Product.objects.create(
            sku="SP-Q04",
            name="Tư vấn",
            unit="Gói",
            unit_price=Decimal("2000000"),
            default_tax_rate=Decimal("10.00"),
        )
        quote = create_quote(
            customer=customer,
            items_data=[QuoteLineInput(product=product, quantity=Decimal("1"), unit_price=Decimal("2000000"))],
        )

        # Update khi DRAFT thành công
        updated = update_quote(
            quote,
            customer=customer,
            items_data=[
                QuoteLineInput(
                    product=product,
                    quantity=Decimal("3"),
                    unit_price=Decimal("2000000"),
                    discount_percent=Decimal("0"),
                    tax_rate=Decimal("10.00"),
                )
            ],
        )
        assert updated.total_amount == Decimal("6000000")

        # Chuyển DRAFT -> SENT
        sent_quote = transition_quote_status(updated, Quote.Status.SENT)
        assert sent_quote.status == Quote.Status.SENT

        # Chặn sửa, chặn xóa, chặn chuyển ngược về DRAFT khi đã SENT
        with pytest.raises(ValidationError):
            update_quote(
                sent_quote,
                customer=customer,
                items_data=[QuoteLineInput(product=product, quantity=Decimal("1"), unit_price=Decimal("1000"))],
            )
        with pytest.raises(ValidationError):
            delete_quote(sent_quote)
        with pytest.raises(ValidationError):
            transition_quote_status(sent_quote, Quote.Status.DRAFT)

        # Chuyển SENT -> CANCELLED hợp lệ; sau đó khóa hoàn toàn
        cancelled = transition_quote_status(sent_quote, Quote.Status.CANCELLED)
        assert cancelled.status == Quote.Status.CANCELLED
        with pytest.raises(ValidationError):
            transition_quote_status(cancelled, Quote.Status.SENT)

    def test_delete_draft_quote_succeeds(self):
        customer = Customer.objects.create(code="KH-Q04", name="Công ty D")
        product = Product.objects.create(
            sku="SP-Q05",
            name="Sản phẩm D",
            unit="Cái",
            unit_price=Decimal("100000"),
            default_tax_rate=Decimal("5.00"),
        )
        quote = create_quote(
            customer=customer,
            items_data=[QuoteLineInput(product=product, quantity=Decimal("1"), unit_price=Decimal("100000"), tax_rate=Decimal("5.00"))],
        )
        delete_quote(quote)
        assert not Quote.objects.filter(pk=quote.pk).exists()

    def test_create_quote_rejects_non_listed_price_and_invalid_quantity(self):
        customer = Customer.objects.create(code="KH-Q05", name="Công ty E")
        product = Product.objects.create(
            sku="SP-Q06",
            name="Sản phẩm E",
            unit="Cái",
            unit_price=Decimal("1000"),
            default_tax_rate=Decimal("0.00"),
        )
        with pytest.raises(ValidationError, match="niêm yết"):
            create_quote(
                customer=customer,
                items_data=[
                    QuoteLineInput(
                        product=product,
                        quantity=Decimal("2.00"),
                        unit_price=Decimal("1000.5"),
                        tax_rate=Decimal("0.00"),
                    )
                ],
            )

        with pytest.raises(ValidationError):
            create_quote(
                customer=customer,
                items_data=[
                    QuoteLineInput(
                        product=product,
                        quantity=Decimal("0.004"),
                        unit_price=Decimal("1000"),
                        tax_rate=Decimal("0.00"),
                    )
                ],
            )


@pytest.mark.django_db
class TestQuoteViewsAndHTMX:
    def test_quote_full_crud_htmx_and_vn_words_flow(self, client):
        call_command("seed_data")
        customer = Customer.objects.filter(is_active=True).first()
        p1 = Product.objects.get(sku="SP-001")
        p2 = Product.objects.get(sku="SP-005")

        # Endpoint HTMX đọc tiền VNĐ thành chữ
        words_resp = client.get(reverse("billing:quote_vn_words"), {"amount": "12346200"})
        assert words_resp.status_code == 200
        assert words_resp.content.decode("utf-8") == (
            "Mười hai triệu ba trăm bốn mươi sáu nghìn hai trăm đồng"
        )

        # Tạo Báo giá qua POST form động (2 dòng hàng)
        create_resp = client.post(
            reverse("billing:quote_create"),
            {
                "customer": str(customer.pk),
                "issue_date": "2026-11-27",
                "valid_until": "2026-12-10",
                "notes": "Báo giá phần mềm và bảo trì",
                "item_product": [str(p1.pk), str(p2.pk)],
                "item_quantity": ["1", "2"],
                "item_unit_price": ["18000000", "4000000"],
                "discount_percent": "5",
                "tax_rate": "8.00",
            },
        )
        assert create_resp.status_code == 302
        quote = Quote.objects.get()
        assert quote.code == "BG-2026-0001"
        assert quote.items.count() == 2
        assert quote.total_amount == Decimal("24700000")

        # Detail page hiển thị số tiền bằng chữ
        detail_resp = client.get(reverse("billing:quote_detail", args=[quote.pk]))
        assert detail_resp.status_code == 200
        detail_html = detail_resp.content.decode("utf-8")
        assert "Hai mươi tư triệu bảy trăm nghìn đồng" in detail_html

        # Sửa Báo giá (còn DRAFT): giữ nguyên giá niêm yết 18.000.000, có thể sửa số lượng & chiết khấu
        tamper_resp = client.post(
            reverse("billing:quote_update", args=[quote.pk]),
            {
                "draft_updated_at": quote.updated_at.isoformat(),
                "customer": str(customer.pk),
                "issue_date": "2026-11-27",
                "valid_until": "2026-12-20",
                "notes": "Thử sửa đơn giá",
                "item_product": [str(p1.pk)],
                "item_quantity": ["2"],
                "item_unit_price": ["15000000"],
                "item_discount_percent": ["0"],
            },
        )
        assert tamper_resp.status_code == 200
        assert "Đơn giá báo giá là giá niêm yết, không thể thay đổi." in tamper_resp.content.decode("utf-8")

        edit_resp = client.post(
            reverse("billing:quote_update", args=[quote.pk]),
            {
                "draft_updated_at": quote.updated_at.isoformat(),
                "customer": str(customer.pk),
                "issue_date": "2026-11-27",
                "valid_until": "2026-12-20",
                "notes": "Đã cập nhật",
                "item_product": [str(p1.pk)],
                "item_quantity": ["2"],
                "item_unit_price": ["18000000"],
                "item_discount_percent": ["0"],
            },
        )
        assert edit_resp.status_code == 302
        quote.refresh_from_db()
        assert quote.total_amount == Decimal("36000000")
        assert quote.items.count() == 1

        # HTMX filter trên danh sách Báo giá
        htmx_list = client.get(
            reverse("billing:quote_list"),
            {"q": quote.code, "status": "DRAFT"},
            HTTP_HX_REQUEST="true",
        )
        assert htmx_list.status_code == 200
        list_html = htmx_list.content.decode("utf-8")
        assert quote.code in list_html
        assert "<html" not in list_html

        # Chuyển trạng thái DRAFT -> SENT qua POST
        trans_resp = client.post(
            reverse("billing:quote_transition", args=[quote.pk]),
            {"target_status": "SENT"},
        )
        assert trans_resp.status_code == 302
        quote.refresh_from_db()
        assert quote.status == Quote.Status.SENT

        # Truy cập trang sửa khi đã SENT -> redirect về detail kèm thông báo lỗi
        blocked_edit = client.get(reverse("billing:quote_update", args=[quote.pk]), follow=True)
        assert blocked_edit.status_code == 200
        assert "không thể chỉnh sửa" in blocked_edit.content.decode("utf-8")

    def test_quote_create_invalid_row_keeps_user_input(self, client):
        call_command("seed_data")
        customer = Customer.objects.filter(is_active=True).first()
        p1 = Product.objects.get(sku="SP-001")

        resp = client.post(
            reverse("billing:quote_create"),
            {
                "customer": str(customer.pk),
                "issue_date": "2026-11-27",
                "item_product": [str(p1.pk)],
                "item_quantity": ["0"],  # Số lượng không hợp lệ
                "item_unit_price": ["18000000"],
                "discount_percent": ["0"],
                "tax_rate": ["0.00"],
            },
        )
        assert resp.status_code == 200
        assert Quote.objects.count() == 0
        assert "Số lượng phải lớn hơn 0" in resp.content.decode("utf-8")

    def test_quote_vn_words_handles_non_finite_and_quote_create_blocks_invalid_inputs(self, client):
        call_command("seed_data")
        customer = Customer.objects.filter(is_active=True).first()
        active_prod = Product.objects.get(sku="SP-001")
        inactive_prod = Product.objects.get(sku="SP-012")

        for bad_amount in ("NaN", "Infinity", "-Infinity", "1e30"):
            words_resp = client.get(reverse("billing:quote_vn_words"), {"amount": bad_amount})
            assert words_resp.status_code == 200
            assert words_resp.content.decode("utf-8") == "Không đồng"

        # Chặn sản phẩm ngừng kinh doanh khi tạo mới
        resp_inactive = client.post(
            reverse("billing:quote_create"),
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
        assert Quote.objects.count() == 0
        assert "ngừng kinh doanh" in resp_inactive.content.decode("utf-8")

        # Chặn NaN, số lượng lẻ và đơn giá lẻ đồng
        for qty, price, expected_msg in (
            ("NaN", "100000", "không hợp lệ"),
            ("0.004", "100000", "Số lượng phải là số nguyên"),
            ("1", "1000.5", "phải là số nguyên"),
        ):
            resp_bad = client.post(
                reverse("billing:quote_create"),
                {
                    "customer": str(customer.pk),
                    "issue_date": "2026-11-27",
                    "item_product": [str(active_prod.pk)],
                    "item_quantity": [qty],
                    "item_unit_price": [price],
                    "discount_percent": ["0"],
                    "tax_rate": ["10.00"],
                },
            )
            assert resp_bad.status_code == 200
            assert Quote.objects.count() == 0
            assert expected_msg in resp_bad.content.decode("utf-8")
