from decimal import Decimal

import pytest
from django.core.management import call_command
from django.urls import reverse

from billing.models import Quote, QuoteItem
from catalog.models import Customer, Product


@pytest.mark.django_db
class TestSeedDataCommand:
    def test_seed_data_creates_6_customers_and_12_products_idempotently(self):
        call_command("seed_data")
        assert Customer.objects.count() == 6
        assert Product.objects.count() == 12

        # Đảm bảo phủ đủ 4 mức thuế suất GTGT 0%, 5%, 8%, 10%
        tax_rates = set(Product.objects.values_list("default_tax_rate", flat=True))
        assert tax_rates == {
            Decimal("0.00"),
            Decimal("5.00"),
            Decimal("8.00"),
            Decimal("10.00"),
        }

        # Chạy lặp lại không sinh trùng
        call_command("seed_data")
        assert Customer.objects.count() == 6
        assert Product.objects.count() == 12


@pytest.mark.django_db
class TestCatalogViews:
    def test_home_overview_renders(self, client):
        call_command("seed_data")
        resp = client.get(reverse("home"))
        assert resp.status_code == 200
        assert "Dashboard Kế toán" in resp.content.decode("utf-8")

    def test_customer_crud_and_htmx_search(self, client):
        call_command("seed_data")

        # List full page
        list_url = reverse("catalog:customer_list")
        resp = client.get(list_url)
        assert resp.status_code == 200
        assert "KH-0001" in resp.content.decode("utf-8")

        # HTMX partial search
        htmx_resp = client.get(
            list_url,
            {"q": "Minh Khang", "is_active": "true"},
            HTTP_HX_REQUEST="true",
        )
        assert htmx_resp.status_code == 200
        body = htmx_resp.content.decode("utf-8")
        assert "KH-0002" in body
        assert "KH-0001" not in body
        assert "<html" not in body

        # Create customer
        create_resp = client.post(
            reverse("catalog:customer_create"),
            {
                "code": "kh-0099",
                "name": "Công ty TNHH Mới Tạo",
                "tax_code": "0311112222",
                "phone": "0901234567",
                "email": "moi@congty.vn",
                "address": "Quận 1, TP.HCM",
                "is_active": "on",
            },
        )
        assert create_resp.status_code == 302
        new_customer = Customer.objects.get(code="KH-0099")
        assert new_customer.name == "Công ty TNHH Mới Tạo"

        # Duplicate code rejected
        dup_resp = client.post(
            reverse("catalog:customer_create"),
            {
                "code": "KH-0099",
                "name": "Trùng mã",
            },
        )
        assert dup_resp.status_code == 200
        assert "đã tồn tại" in dup_resp.content.decode("utf-8")

        # Update customer
        edit_resp = client.post(
            reverse("catalog:customer_update", args=[new_customer.pk]),
            {
                "code": "KH-0099",
                "name": "Công ty TNHH Đã Cập Nhật",
                "tax_code": "0311112222",
                "phone": "0901234567",
                "email": "moi@congty.vn",
                "address": "Quận 3, TP.HCM",
                "is_active": "on",
            },
        )
        assert edit_resp.status_code == 302
        new_customer.refresh_from_db()
        assert new_customer.name == "Công ty TNHH Đã Cập Nhật"

        # Toggle active
        toggle_resp = client.post(
            reverse("catalog:customer_toggle_active", args=[new_customer.pk])
        )
        assert toggle_resp.status_code == 302
        new_customer.refresh_from_db()
        assert new_customer.is_active is False

        # Delete customer without documents -> succeeds
        del_resp = client.post(
            reverse("catalog:customer_delete", args=[new_customer.pk])
        )
        assert del_resp.status_code == 302
        assert not Customer.objects.filter(pk=new_customer.pk).exists()

    def test_customer_delete_blocked_when_referenced_by_quote(self, client):
        customer = Customer.objects.create(code="KH-LOCK", name="Công ty Có Báo Giá")
        Quote.objects.create(
            code="BG-202611-0100",
            customer=customer,
            customer_name_snapshot=customer.name,
        )
        resp = client.post(
            reverse("catalog:customer_delete", args=[customer.pk]),
            follow=True,
        )
        assert resp.status_code == 200
        assert Customer.objects.filter(pk=customer.pk).exists()
        assert "Không thể xóa khách hàng" in resp.content.decode("utf-8")

    def test_product_crud_htmx_and_protect_delete(self, client):
        call_command("seed_data")

        list_url = reverse("catalog:product_list")
        htmx_resp = client.get(
            list_url,
            {"default_tax_rate": "8.00", "is_active": "true"},
            HTTP_HX_REQUEST="true",
        )
        assert htmx_resp.status_code == 200
        body = htmx_resp.content.decode("utf-8")
        assert "SP-005" in body
        assert "SP-001" not in body
        assert "<html" not in body
        assert "Đơn giá đã bao gồm thuế" in body and "Thuế suất nội bộ" in body
        form = client.get(reverse("catalog:product_create")).content.decode()
        assert "đơn giá đã bao gồm thuế" in form and "Thuế suất nội bộ" in form

        # Create product with default discount
        create_resp = client.post(
            reverse("catalog:product_create"),
            {
                "sku": "sp-099",
                "name": "Gói Kiểm toán Nội bộ",
                "unit": "Gói",
                "unit_price": "12500000",
                "default_discount_percent": "5.04",
                "default_tax_rate": "10.00",
                "description": "Dịch vụ kiểm toán cuối năm",
                "is_active": "on",
            },
        )
        assert create_resp.status_code == 302
        product = Product.objects.get(sku="SP-099")
        assert product.unit_price == Decimal("12500000")
        assert product.default_discount_percent == Decimal("5.04")
        assert "5.04%" in client.get(list_url).content.decode("utf-8")

        # Invalid default discount rejected
        for bad_disc in ("-1", "101", "5.005"):
            bad_disc_resp = client.post(
                reverse("catalog:product_create"),
                {
                    "sku": "SP-BADDISC",
                    "name": "Chiết khấu sai",
                    "unit": "Cái",
                    "unit_price": "5000",
                    "default_discount_percent": bad_disc,
                    "default_tax_rate": "10.00",
                },
            )
            assert bad_disc_resp.status_code == 200
            assert not Product.objects.filter(sku="SP-BADDISC").exists()

        # Negative price rejected
        bad_resp = client.post(
            reverse("catalog:product_create"),
            {
                "sku": "SP-BAD",
                "name": "Giá âm",
                "unit": "Cái",
                "unit_price": "-5000",
                "default_tax_rate": "10.00",
            },
        )
        assert bad_resp.status_code == 200
        assert not Product.objects.filter(sku="SP-BAD").exists()

        # Attach product to QuoteItem -> delete blocked gracefully
        customer = Customer.objects.first()
        quote = Quote.objects.create(
            code="BG-202611-0101",
            customer=customer,
            customer_name_snapshot=customer.name,
        )
        QuoteItem.objects.create(
            quote=quote,
            product=product,
            product_name_snapshot=product.name,
            unit_snapshot=product.unit,
            quantity=Decimal("1.00"),
            unit_price=product.unit_price,
            discount_percent=Decimal("0.00"),
            tax_rate=product.default_tax_rate,
        )
        del_resp = client.post(
            reverse("catalog:product_delete", args=[product.pk]),
            follow=True,
        )
        assert del_resp.status_code == 200
        assert Product.objects.filter(pk=product.pk).exists()
        assert "Không thể xóa sản phẩm" in del_resp.content.decode("utf-8")
