from uuid import uuid4

import pytest

from billing.forms import PaymentForm

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("amount", ["2200000", "2.200.000"])
def test_payment_amount_accepts_vnd_grouping(amount):
    form = PaymentForm({
        "request_id": str(uuid4()), "payment_date": "2026-12-27",
        "method": "CASH", "amount": amount,
    })
    assert form.is_valid(), form.errors
    assert form.cleaned_data["amount"] == 2200000
    assert 'value="2.200.000"' in str(form["amount"])


@pytest.mark.parametrize("amount", ["2.20.000", "1.5", "-100", "0"])
def test_payment_amount_rejects_invalid_values(amount):
    form = PaymentForm({
        "request_id": str(uuid4()), "payment_date": "2026-12-27",
        "method": "CASH", "amount": amount,
    })
    assert not form.is_valid()
    assert "amount" in form.errors
