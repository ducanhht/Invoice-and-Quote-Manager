import re
import sqlite3
from contextlib import closing
from decimal import Decimal
from io import BytesIO
from urllib.parse import urlencode

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from billing.models import Invoice, Quote
from billing.services import (
    DocumentLineInput, convert_quote_to_invoice, create_invoice, create_quote, issue_invoice,
    record_payment, transition_quote_status, update_quote,
)
from catalog.forms import ProductForm
from catalog.models import Customer, Product
from config import backups


@pytest.fixture
def sale(db):
    buyer = Customer.objects.create(name="Khách", code="KH-A", phone="0900000000", address="Hà Nội")
    product = Product.objects.create(name="Bàn", sku="SP-A", unit_price=100)
    return dict(customer=buyer, items_data=[DocumentLineInput(product, Decimal(1), Decimal(100))])


def payload(doc):
    item = doc.items.get()
    return {
        "customer": doc.customer_id, "issue_date": doc.issue_date.isoformat(),
        "item_id": item.pk, "item_product": item.product_id, "item_quantity": "1",
        "item_unit_price": "100", "discount_percent": "0",
    }


@pytest.mark.parametrize("kind", ["quote", "invoice", "converted"])
def test_edit_requires_current_revision_and_keeps_rejected_input(client, sale, kind):
    if kind == "converted":
        doc = convert_quote_to_invoice(transition_quote_status(create_quote(**sale), Quote.Status.SENT))
        kind = "invoice"
    else:
        doc = (create_quote if kind == "quote" else create_invoice)(**sale)
    url = reverse(f"billing:{kind}_update", args=[doc.pk])
    data = payload(doc)
    initial = client.get(url).content.decode()
    revision = re.search(r'name="draft_updated_at" value="([^"]+)"', initial)[1]
    assert revision == doc.updated_at.isoformat()
    for invalid in ({}, {"draft_updated_at": "bad"}):
        assert client.post(url, {**data, **invalid, "notes": "old"}).status_code == 200
        doc.refresh_from_db()
        assert not doc.notes
    data["draft_updated_at"] = revision
    assert client.post(url, {**data, "notes": "first", "due_date": doc.issue_date.isoformat()}).status_code == 302
    second = client.post(url, {**data, "notes": "second"})
    assert second.status_code == 200
    assert "Bản nháp đã thay đổi" in second.content.decode()
    assert second.context["form"]["notes"].value() == "second"
    assert second.context["form"]["draft_updated_at"].value() == revision
    doc.refresh_from_db()
    assert doc.notes == "first"
    if kind == "invoice":
        assert doc.due_date == doc.issue_date


@pytest.mark.parametrize("can_add,can_view", [(False, False), (True, False), (False, True), (True, True)])
def test_payment_visibility_independent_of_collection(db, django_user_model, sale, can_add, can_view):
    doc = create_invoice(**sale)
    doc = issue_invoice(doc, draft_updated_at=doc.updated_at)
    payment = record_payment(invoice=doc, amount=Decimal(10), collected_by_name="operator-test",
                             bank_transaction_code="ref-test", notes="note-test")
    user = django_user_model.objects.create_user("cashier")
    perms = ["view_invoice"]
    if can_add:
        perms.append("add_payment")
    if can_view:
        perms.append("view_payment")
    user.user_permissions.add(*Permission.objects.filter(codename__in=perms))
    browser = Client()
    browser.force_login(user)
    response = browser.get(reverse("billing:invoice_detail", args=[doc.pk]))
    text = response.content.decode()
    assert response.status_code == 200
    assert ('id="payment"' in text) == can_add
    assert (response.context["payments"] is not None) == can_view
    for token in (payment.receipt_number, "operator-test", "ref-test", "note-test", "Lịch sử thanh toán"):
        assert (token in text) == can_view
    assert browser.get(reverse("billing:payment_list")).status_code == (200 if can_view else 403)


def test_staff_read_only_catalog_and_restricted_payment_admin(sale, django_user_model):
    user = django_user_model.objects.create_user("staff-reader", is_staff=True)
    user.user_permissions.add(*Permission.objects.filter(
        codename__in=["view_invoice", "change_payment", "view_customer", "view_product"]
    ))
    doc = create_invoice(**sale)
    doc = issue_invoice(doc, draft_updated_at=doc.updated_at)
    payment = record_payment(invoice=doc, amount=Decimal(10), notes="restricted-note")
    browser = Client()
    browser.force_login(user)
    for name, obj in [("customer", sale["customer"]), ("product", sale["items_data"][0].product)]:
        url = reverse(f"admin:catalog_{name}_change", args=[obj.pk])
        assert browser.get(url).status_code == 200
        assert browser.post(url, {"name": "invalid"}).status_code == 403
    invoice_url = reverse("admin:billing_invoice_change", args=[doc.pk])
    payment_url = reverse("admin:billing_payment_change", args=[payment.pk])
    assert browser.get(payment_url).status_code == 403
    assert b"restricted-note" not in browser.get(invoice_url).content
    user.user_permissions.add(Permission.objects.get(codename="view_payment"))
    assert b"restricted-note" in browser.get(invoice_url).content
    assert browser.get(payment_url).status_code == 200


@pytest.mark.parametrize("price", ["1e6", "2E+3", "-1", "1.0", "1,000", "1_000", "9" * 19])
def test_catalog_rejects_non_integer_notation(db, price):
    form = ProductForm(dict(sku="TEST", name="Bàn", unit="Cái", unit_price=price, default_tax_rate="8.00"))
    assert not form.is_valid() and "unit_price" in form.errors


def test_vat_filter_uses_html_values(client):
    call_command("seed_data")
    url = reverse("catalog:product_list")
    html = client.get(url).content.decode()
    options = re.findall(r'<option value="([^"]+)"[^>]*>\s*VAT (\d+)%', html)
    assert len(options) == 4
    for value, rate in options:
        response = client.get(url, {"default_tax_rate": value, "is_active": "true"}, HTTP_HX_REQUEST="true")
        products = list(response.context["products"])
        assert products and all(p.default_tax_rate == int(rate) and p.is_active for p in products)
        assert len(products) == {"0": 2, "5": 2, "8": 4, "10": 3}[rate]


@pytest.mark.parametrize("kind", ["customer", "product"])
def test_admin_uses_catalog_normalization_and_db_uniqueness(client, kind):
    if kind == "customer":
        model, field, extra = Customer, "code", dict(phone="0123456789", address="Hà Nội")
    else:
        model, field, extra = Product, "sku", dict(unit_price="99", unit="Cái", default_tax_rate="8.00")
    url = reverse(f"admin:catalog_{kind}_add")
    data = {field: " abc ", "name": "Test", **extra}
    if kind == "product":
        assert client.post(url, {**data, "unit_price": "1e6"}).status_code == 200
        assert not model.objects.exists()
    assert client.post(url, data).status_code == 302
    assert getattr(model.objects.get(), field) == "ABC"
    assert "đã tồn tại" in client.post(url, {**data, field: "aBc"}).content.decode()
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.create(**{**data, field: " abc "})
    assert model.objects.count() == 1


def test_sku_survives_edit_conversion_and_new_catalog_value(client, sale):
    quote = create_quote(**sale)
    product = sale["items_data"][0].product
    product.sku = "SKU-CHANGED"
    product.save()
    quote = update_quote(quote, **sale)
    invoice = convert_quote_to_invoice(transition_quote_status(quote, Quote.Status.SENT))
    for kind, doc in [("quote", quote), ("invoice", invoice)]:
        assert doc.items.get().sku_snapshot == "SP-A"
        html = client.get(reverse(f"billing:{kind}_detail", args=[doc.pk])).content
        assert b"SP-A" in html and b"SKU-CHANGED" not in html
    assert create_invoice(**sale).items.get().sku_snapshot == "SKU-CHANGED"


@pytest.mark.parametrize("kind", ["quote", "invoice"])
def test_maximum_document_and_reject_excess_without_partial_save(client, settings, sale, kind):
    model = Quote if kind == "quote" else Invoice
    url = reverse(f"billing:{kind}_create")
    for size in (249, settings.DOCUMENT_MAX_ROWS, settings.DOCUMENT_MAX_ROWS + 1):
        data = dict(customer=sale["customer"].pk, issue_date=timezone.localdate().isoformat(),
                    item_id=[""] * size, item_product=[sale["items_data"][0].product.pk] * size,
                    item_unit_price=["100"] * size, item_quantity=["1"] * size, discount_percent="0")
        result = client.post(url, urlencode(data, doseq=True), content_type="application/x-www-form-urlencoded")
        if size <= settings.DOCUMENT_MAX_ROWS:
            assert result.status_code == 302
            assert model.objects.latest("pk").items.count() == size
        else:
            assert result.status_code == 200 and "tối đa" in result.content.decode()
    assert model.objects.count() == 2


def test_independent_debt_and_payment_pagination(client, sale):
    for _ in range(27):
        doc = create_invoice(**sale)
        doc = issue_invoice(doc, draft_updated_at=doc.updated_at)
        record_payment(invoice=doc, amount=Decimal(10), notes="lọc")
    url = reverse("billing:payment_list")
    first = client.get(url, {"q": "lọc"})
    last = client.get(url, {"q": "lọc", "page": 2, "debt_page": 2})
    for key in ("open_invoices", "payments"):
        assert len(first.context[key]) == 25 and len(last.context[key]) == 2
        assert not set(first.context[key]).intersection(last.context[key])
    assert last.context["filtered_count"] == 27
    partial = client.get(url, {"q": "lọc", "debt_page": 2}, HTTP_HX_REQUEST="true")
    assert b'debt_page=2' in partial.content and b'hx-swap-oob="true"' in partial.content
    assert len(partial.context["payments"]) == 25
    assert len(partial.context["open_invoices"]) == 2


def test_bad_snapshot_never_replaces_previous_backup(tmp_path, settings, monkeypatch):
    source = tmp_path / "example.sqlite3"
    monkeypatch.setattr(backups, "sqlite_path", lambda: source)
    settings.SQLITE_BACKUP_DIR = str(tmp_path / "snapshots")
    with closing(sqlite3.connect(source)) as db:
        db.executescript("CREATE TABLE a (id INTEGER PRIMARY KEY); CREATE TABLE b (id INTEGER REFERENCES a);")
        previous = backups.backup_sqlite(automatic=True)
        contents = previous.read_bytes()
        db.execute("INSERT INTO b VALUES (1)")
        db.commit()
        with pytest.raises(ValueError, match="khóa ngoại"):
            backups.backup_sqlite(automatic=True)
        assert previous.read_bytes() == contents
