from collections import Counter

from django.db import migrations, models


def number_payments(apps, schema_editor):
    db = schema_editor.connection.alias
    Payment = apps.get_model("billing", "Payment")
    Sequence = apps.get_model("billing", "DocumentSequence")
    payments = Payment.objects.using(db)
    payments.filter(method="BANK_TRANSFER").exclude(reference_code="").update(
        bank_transaction_code=models.F("reference_code"), reference_code="",
    )
    counters = Counter()
    rows = list(payments.only("pk", "payment_date").order_by("payment_date", "created_at", "pk"))
    for payment in rows:
        day = payment.payment_date.strftime("%Y%m%d")
        counters[day] += 1
        payment.receipt_number = f"PT-{day}-{counters[day]:03d}"
    payments.bulk_update(rows, ["receipt_number"], batch_size=500)
    Sequence.objects.using(db).bulk_create([
        Sequence(doc_type="PT", period_yyyymm=day, last_number=count)
        for day, count in counters.items()
    ])


def restore_references(apps, schema_editor):
    db = schema_editor.connection.alias
    Payment = apps.get_model("billing", "Payment")
    Sequence = apps.get_model("billing", "DocumentSequence")
    Payment.objects.using(db).filter(method="BANK_TRANSFER").update(
        reference_code=models.F("bank_transaction_code"),
    )
    Sequence.objects.using(db).filter(doc_type="PT").delete()


class Migration(migrations.Migration):
    dependencies = [("billing", "0008_inclusive_pricing")]

    operations = [
        migrations.AlterField(
            model_name="documentsequence",
            name="doc_type",
            field=models.CharField(
                choices=[("BG", "Báo giá"), ("HD", "Phiếu bán hàng"),
                         ("HD-NUM", "Số thứ tự phát hành"), ("PT", "Phiếu thu")],
                max_length=10, verbose_name="Loại chứng từ",
            ),
        ),
        migrations.AlterField(
            model_name="documentsequence", name="period_yyyymm",
            field=models.CharField(max_length=8, verbose_name="Kỳ phát hành"),
        ),
        migrations.AlterField(
            model_name="payment", name="reference_code",
            field=models.CharField(blank=True, default="", editable=False, max_length=64, verbose_name="Mã tham chiếu cũ"),
        ),
        migrations.AddField(
            model_name="payment", name="bank_transaction_code",
            field=models.CharField(blank=True, default="", max_length=64, verbose_name="Mã giao dịch ngân hàng"),
        ),
        migrations.AddField(
            model_name="payment", name="receipt_number",
            field=models.CharField(null=True, editable=False, max_length=32, verbose_name="Số phiếu thu"),
        ),
        migrations.RunPython(number_payments, restore_references),
        migrations.AlterField(
            model_name="payment", name="receipt_number",
            field=models.CharField(unique=True, editable=False, max_length=32, verbose_name="Số phiếu thu"),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(condition=~models.Q(receipt_number=""), name="chk_payment_receipt_number"),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=models.Q(method="BANK_TRANSFER") | models.Q(bank_transaction_code=""),
                name="chk_payment_bank_transfer_code",
            ),
        ),
    ]
