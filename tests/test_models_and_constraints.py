from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from billing.models import DocumentSequence, Invoice, InvoiceItem, Payment, Quote, QuoteItem
from billing.services import calculate_line_amounts, generate_document_code, round_vnd
from catalog.models import Customer, Product


@pytest.mark.django_db
class TestModelsAndConstraints:
    def test_customer_and_product_decimal_storage(self):
        customer = Customer.objects.create(
            code="KH-TEST01",
            name="Công ty TNHH Kiểm Thử",
            tax_code="0319999999",
        )
        product = Product.objects.create(
            sku="SP-TEST01",
            name="Dịch vụ Kế toán",
            unit="Tháng",
            unit_price=Decimal("3500000"),
            default_tax_rate=Decimal("8.00"),
        )
        product.refresh_from_db()
        assert customer.is_active is True
        assert isinstance(product.unit_price, Decimal)
        assert isinstance(product.default_tax_rate, Decimal)
        assert product.unit_price == Decimal("3500000")
        assert product.default_tax_rate == Decimal("8.00")

    def test_protect_prevents_deleting_customer_with_quote_or_invoice(self):
        customer = Customer.objects.create(code="KH-PROT1", name="Khách hàng có chứng từ")
        Quote.objects.create(
            code="BG-202611-0001",
            customer=customer,
            customer_name_snapshot=customer.name,
        )
        with pytest.raises(ProtectedError):
            customer.delete()

        assert customer.has_related_documents is True

    def test_protect_prevents_deleting_product_with_quote_item(self):
        customer = Customer.objects.create(code="KH-PROT2", name="Công ty B")
        product = Product.objects.create(
            sku="SP-PROT1",
            name="Phần mềm A",
            unit="Gói",
            unit_price=Decimal("10000000"),
            default_tax_rate=Decimal("0.00"),
        )
        quote = Quote.objects.create(
            code="BG-202611-0002",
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
        with pytest.raises(ProtectedError):
            product.delete()

        assert product.has_related_documents is True

    def test_unique_active_invoice_prevents_duplicate_conversion(self):
        customer = Customer.objects.create(code="KH-O2O", name="Công ty OneToOne")
        quote = Quote.objects.create(
            code="BG-202611-0003",
            customer=customer,
            customer_name_snapshot=customer.name,
        )
        Invoice.objects.create(
            code="HD-202611-0001",
            source_quote=quote,
            customer=customer,
            customer_name_snapshot=customer.name,
        )
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Invoice.objects.create(
                    code="HD-202611-0002",
                    source_quote=quote,
                    customer=customer,
                    customer_name_snapshot=customer.name,
                )

    def test_db_check_constraints_reject_invalid_product_and_payment(self):
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(
                    sku="SP-NEG",
                    name="Giá âm",
                    unit="Cái",
                    unit_price=Decimal("-100"),
                    default_tax_rate=Decimal("10.00"),
                )

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(
                    sku="SP-BADTAX",
                    name="Thuế sai",
                    unit="Cái",
                    unit_price=Decimal("100000"),
                    default_tax_rate=Decimal("7.00"),
                )

        customer = Customer.objects.create(code="KH-PAY", name="Công ty Thanh toán")
        invoice = Invoice.objects.create(
            code="HD-202611-0009",
            customer=customer,
            customer_name_snapshot=customer.name,
        )
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Payment.objects.create(invoice=invoice, amount=Decimal("0"))

    def test_generate_document_code_sequential_and_period_isolated(self):
        nov_date = date(2026, 11, 25)
        dec_date = date(2026, 12, 1)

        assert generate_document_code(DocumentSequence.DocType.QUOTE, nov_date) == "BG-2026-0001"
        assert generate_document_code(DocumentSequence.DocType.QUOTE, nov_date) == "BG-2026-0002"
        assert generate_document_code(DocumentSequence.DocType.INVOICE, nov_date) == "HD-2026-0001"
        assert generate_document_code(DocumentSequence.DocType.QUOTE, dec_date) == "BG-2026-0003"


class TestFinancialCalculations:
    def test_round_vnd_half_up_and_no_float(self):
        assert round_vnd(Decimal("100.5")) == Decimal("101")
        assert round_vnd(Decimal("100.49")) == Decimal("100")
        assert round_vnd(Decimal("101.5")) == Decimal("102")
        with pytest.raises(TypeError):
            round_vnd(100.5)  # type: ignore[arg-type]

    def test_calculate_line_amounts_exact_vnd(self):
        result = calculate_line_amounts(
            quantity=Decimal("3.00"),
            unit_price=Decimal("1250000"),
            discount_percent=Decimal("5.00"),
            tax_rate=Decimal("8.00"),
        )
        # subtotal = 3,750,000
        # discount = 3,750,000 * 5% = 187,500
        # total    = 3,562,500
        # included tax = round(3,562,500 * 8 / 108)
        assert result.line_subtotal == Decimal("3750000")
        assert result.line_discount == Decimal("187500")
        assert result.line_net == Decimal("3298611")
        assert result.line_tax == Decimal("263889")
        assert result.line_total == Decimal("3562500")

    def test_calculate_line_amounts_validation_errors(self):
        with pytest.raises(TypeError):
            calculate_line_amounts(
                quantity=1.5,  # type: ignore[arg-type]
                unit_price=Decimal("100000"),
            )
        with pytest.raises(ValidationError):
            calculate_line_amounts(
                quantity=Decimal("0"),
                unit_price=Decimal("100000"),
            )
        with pytest.raises(ValidationError):
            calculate_line_amounts(
                quantity=Decimal("1"),
                unit_price=Decimal("100000"),
                discount_percent=Decimal("105.00"),
            )
        with pytest.raises(ValidationError):
            calculate_line_amounts(
                quantity=Decimal("1"),
                unit_price=Decimal("100000"),
                tax_rate=Decimal("12.00"),
            )
