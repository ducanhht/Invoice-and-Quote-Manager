from django.contrib import admin

from billing.models import (
    DocumentSequence,
    Invoice,
    InvoiceItem,
    Payment,
    Quote,
    QuoteItem,
)


class ReadOnlyBillingAdmin:
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DocumentSequence)
class DocumentSequenceAdmin(ReadOnlyBillingAdmin, admin.ModelAdmin):
    list_display = ("doc_type", "period_yyyymm", "last_number")
    list_filter = ("doc_type", "period_yyyymm")
    ordering = ("-period_yyyymm", "doc_type")


class QuoteItemInline(ReadOnlyBillingAdmin, admin.TabularInline):
    model = QuoteItem
    exclude = ("tax_rate", "line_tax", "line_net")
    extra = 0


@admin.register(Quote)
class QuoteAdmin(ReadOnlyBillingAdmin, admin.ModelAdmin):
    exclude = ("tax_rate", "tax_amount", "net_amount")
    list_display = (
        "code",
        "customer_name_snapshot",
        "created_by_name",
        "issue_date",
        "valid_until",
        "status",
        "total_amount",
    )
    list_filter = ("status", "issue_date")
    search_fields = ("code", "customer_name_snapshot", "customer_tax_code_snapshot")
    inlines = [QuoteItemInline]


class InvoiceItemInline(ReadOnlyBillingAdmin, admin.TabularInline):
    model = InvoiceItem
    exclude = ("tax_rate", "line_tax", "line_net")
    extra = 0


class ReadOnlyPaymentAdmin(ReadOnlyBillingAdmin):
    def has_view_permission(self, request, obj=None):
        return request.user.has_perms(("billing.view_invoice", "billing.view_payment"))


class PaymentInline(ReadOnlyPaymentAdmin, admin.TabularInline):
    model = Payment
    extra = 0


@admin.register(Invoice)
class InvoiceAdmin(ReadOnlyBillingAdmin, admin.ModelAdmin):
    exclude = ("tax_rate", "tax_amount", "net_amount")
    list_display = (
        "code",
        "customer_name_snapshot",
        "created_by_name",
        "issue_date",
        "due_date",
        "status",
        "total_amount",
        "amount_paid",
        "amount_due",
    )
    list_filter = ("status", "issue_date", "due_date")
    search_fields = ("code", "customer_name_snapshot", "customer_tax_code_snapshot")
    inlines = [InvoiceItemInline, PaymentInline]


@admin.register(Payment)
class PaymentAdmin(ReadOnlyPaymentAdmin, admin.ModelAdmin):
    list_display = (
        "receipt_number", "invoice", "payment_date", "amount", "method", "collected_by_name", "bank_transaction_code",
    )
    list_filter = ("method", "payment_date")
    search_fields = ("receipt_number", "invoice__code", "bank_transaction_code", "notes")
