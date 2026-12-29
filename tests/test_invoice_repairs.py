from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse

from billing.models import Invoice, Payment, Quote
from billing.services import (
    DocumentLineInput,
    convert_quote_to_invoice,
    create_invoice,
    create_quote,
    issue_invoice,
    transition_quote_status,
    update_invoice,
    update_quote,
)
from catalog.fields import MAX_VND
from catalog.models import Customer, Product


@pytest.fixture
def records(db):
    customer = Customer.objects.create(code="KH-KT", name="Tên cũ", phone="0900000001", address="Hà Nội")
    product = Product.objects.create(sku="SP-KT", name="Hàng cũ", unit="Hộp", unit_price=100)
    return customer, product


def line(product, *, price=100, quantity=1, item_id=None):
    return DocumentLineInput(
        product, Decimal(quantity), Decimal(price), tax_rate=Decimal(0), item_id=item_id
    )


@pytest.mark.django_db
def test_anonymous_redirect_and_read_only_role(django_user_model):
    browser = Client()
    listing = reverse("billing:invoice_list")
    assert browser.get(listing).url.startswith(reverse("login"))
    reader = django_user_model.objects.create_user(username="reader")
    reader.user_permissions.add(Permission.objects.get(content_type__app_label="billing", codename="view_invoice"))
    browser.force_login(reader)
    assert browser.get(listing).status_code == 200
    assert browser.get(reverse("billing:invoice_create")).status_code == 403
    assert browser.get(reverse("billing:payment_list")).status_code == 403


def test_duplicate_partial_payment_and_admin_read_only(client, records):
    customer, product = records
    draft = create_invoice(customer=customer, items_data=[line(product)])
    invoice = issue_invoice(draft, draft_updated_at=draft.updated_at)
    detail = client.get(reverse("billing:invoice_detail", args=[invoice.pk]))
    request_id = str(detail.context["payment_form"]["request_id"].value())
    data = {"request_id": request_id, "amount": "40", "payment_date": "2026-12-11", "method": Payment.Method.CASH}
    payment_url = reverse("billing:invoice_add_payment", args=[invoice.pk])
    assert client.post(payment_url, data).status_code == 302
    assert client.post(payment_url, data).status_code == 302
    assert client.post(payment_url, {**data, "amount": "20"}).status_code == 302
    assert invoice.payments.count() == 1
    invoice.refresh_from_db()
    assert (invoice.amount_paid, invoice.amount_due) == (Decimal(40), Decimal(60))

    payment = invoice.payments.get()
    assert payment.receipt_number == "PT-20261211-001"
    payment_admin = reverse("admin:billing_payment_change", args=[payment.pk])
    assert client.get(payment_admin).status_code == 200
    assert client.post(payment_admin, {"amount": "60"}).status_code == 403
    assert client.get(reverse("admin:billing_payment_add")).status_code == 403
    assert client.post(reverse("admin:billing_payment_delete", args=[payment.pk]), {"post": "yes"}).status_code == 403

    invoice_admin = reverse("admin:billing_invoice_change", args=[invoice.pk])
    assert client.get(invoice_admin).status_code == 200
    assert client.post(invoice_admin, {"status": Invoice.Status.CANCELLED}).status_code == 403

    assert client.post(payment_url, {**data, "request_id": str(uuid4())}).status_code == 302
    invoice.refresh_from_db()
    assert (invoice.amount_paid, invoice.amount_due) == (Decimal(80), Decimal(20))
    assert invoice.payments.exclude(pk=payment.pk).get().receipt_number == "PT-20261211-002"


def test_receipt_number_by_payment_day_and_bank_reference(client, records):
    customer, product = records
    invoices = []
    for _ in range(2):
        draft = create_invoice(customer=customer, items_data=[line(product)])
        invoices.append(issue_invoice(draft, draft_updated_at=draft.updated_at))

    def pay(invoice, day, method, bank_code=""):
        data = {
            "request_id": str(uuid4()), "amount": "10", "payment_date": day, "method": method,
            "receipt_number": "PT-FAKE", "bank_transaction_code": bank_code,
        }
        url = reverse("billing:invoice_add_payment", args=[invoice.pk])
        response = client.post(url, data, follow=True)
        payment = invoice.payments.get(request_id=data["request_id"])
        assert payment.receipt_number in response.content.decode()
        return payment

    first, second = invoices
    cash = pay(first, "2026-12-11", Payment.Method.CASH, "ignore-for-cash")
    assert cash.receipt_number == "PT-20261211-001"
    assert cash.bank_transaction_code == ""
    transfer = pay(second, "2026-12-11", Payment.Method.BANK_TRANSFER, " FT12345 ")
    assert transfer.receipt_number == "PT-20261211-002"
    assert transfer.bank_transaction_code == "FT12345"
    previous_day = pay(first, "2026-12-10", Payment.Method.BANK_TRANSFER)
    assert previous_day.receipt_number == "PT-20261210-001"
    assert previous_day.bank_transaction_code == ""
    for keyword in ("pt-20261211-002", "ft12345"):
        result = client.get(reverse("billing:payment_list"), {"q": keyword}, HTTP_HX_REQUEST="true")
        assert list(result.context["payments"]) == [transfer]
        assert transfer.receipt_number in result.content.decode()
        assert transfer.bank_transaction_code in result.content.decode()


def test_vnd_round_trip_and_overflow_validation(client, records):
    customer, product = records
    amount = 1234567890123456
    product.unit_price = amount
    product.save(update_fields=["unit_price"])
    product.refresh_from_db()
    assert product.unit_price == Decimal(amount)

    draft = create_invoice(customer=customer, items_data=[line(product, price=amount)])
    invoice = issue_invoice(draft, draft_updated_at=draft.updated_at)
    invoice.refresh_from_db()
    assert invoice.total_amount == invoice.amount_due == invoice.items.get().line_total == Decimal(amount)
    assert client.post(reverse("billing:invoice_add_payment", args=[invoice.pk]), {
        "request_id": str(uuid4()), "amount": str(amount), "payment_date": "2026-12-11", "method": Payment.Method.CASH,
    }).status_code == 302
    invoice.refresh_from_db()
    assert invoice.amount_paid == invoice.payments.get().amount == Decimal(amount)
    assert invoice.status == Invoice.Status.PAID

    old_count = Invoice.objects.count()
    response = client.post(reverse("billing:invoice_create"), {
        "customer": customer.pk, "issue_date": "2026-12-11", "item_product": str(product.pk),
        "item_quantity": "1000000000", "item_unit_price": "1000000000", "tax_rate": "0",
    })
    assert response.status_code == 200
    assert "18 chữ số" in response.content.decode()
    with pytest.raises(ValidationError, match="18 chữ số"):
        create_invoice(customer=customer, items_data=[line(product, price=MAX_VND), line(product)])
    assert Invoice.objects.count() == old_count


@pytest.mark.parametrize("create,update,prefix", [(create_invoice, update_invoice, "HD"), (create_quote, update_quote, "BG")])
def test_draft_retains_unchanged_snapshots_and_reissues_code_in_new_year(create, update, prefix, records):
    customer, product = records
    document = create(customer=customer, items_data=[line(product)], issue_date=date(2026, 12, 11))
    original_item = document.items.get()
    customer.name, customer.phone = "Tên mới", "0900000002"
    customer.save(update_fields=["name", "phone"])
    product.name, product.unit = "Hàng mới", "Cái"
    product.save(update_fields=["name", "unit"])

    updated = update(document, customer=customer, items_data=[line(product, item_id=original_item.pk)],
                     issue_date=date(2027, 1, 1), notes="Đổi ghi chú")
    assert updated.code == f"{prefix}-2027-0001"
    assert (updated.customer_name_snapshot, updated.customer_phone_snapshot) == ("Tên cũ", "0900000001")
    item = updated.items.get()
    assert (item.product_name_snapshot, item.unit_snapshot) == ("Hàng cũ", "Hộp")


def test_converted_invoice_and_print_keep_quote_phone(client, records):
    customer, product = records
    quote = create_quote(customer=customer, items_data=[line(product)])
    customer.phone = "0900000002"
    customer.save(update_fields=["phone"])
    invoice = convert_quote_to_invoice(transition_quote_status(quote, Quote.Status.SENT))
    response = client.get(reverse("billing:invoice_print", args=[invoice.pk]))
    assert b"0900000001" in response.content
    assert b"0900000002" not in response.content


def test_internal_document_ignores_personal_id(client, records):
    customer, product = records
    invoice = create_invoice(customer=customer, items_data=[line(product)])
    edit_url = reverse("billing:invoice_update", args=[invoice.pk])
    print_url = reverse("billing:invoice_print", args=[invoice.pk])
    data = {
        "customer": customer.pk,
        "issue_date": invoice.issue_date.isoformat(),
        "draft_updated_at": invoice.updated_at.isoformat(),
        "item_id": invoice.items.get().pk,
        "item_product": product.pk,
        "item_quantity": "1",
        "item_unit_price": "100",
        "tax_rate": "0",
    }

    assert b"buyer_personal_id" not in client.get(edit_url).content
    assert client.post(edit_url, {**data, "buyer_personal_id": "012345678901"}).status_code == 302
    invoice.refresh_from_db()
    assert not hasattr(invoice, "buyer_personal_id")
    assert b"012345678901" not in client.get(print_url).content
