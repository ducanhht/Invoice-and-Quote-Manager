import django_filters
from django.db.models import Q
from django.utils import timezone

from billing.models import Invoice, Payment, Quote
from catalog.models import Customer


class QuoteFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(
        method="filter_search",
        label="Tìm kiếm",
    )
    status = django_filters.ChoiceFilter(
        choices=Quote.Status.choices,
        empty_label="Tất cả trạng thái",
        label="Trạng thái",
    )
    customer = django_filters.ModelChoiceFilter(
        queryset=Customer.objects.order_by("code"),
        empty_label="Tất cả khách hàng",
        label="Khách hàng",
    )
    issue_date_from = django_filters.DateFilter(
        field_name="issue_date",
        lookup_expr="gte",
        label="Từ ngày",
    )
    issue_date_to = django_filters.DateFilter(
        field_name="issue_date",
        lookup_expr="lte",
        label="Đến ngày",
    )

    class Meta:
        model = Quote
        fields = ["q", "status", "customer", "issue_date_from", "issue_date_to"]

    def filter_search(self, queryset, name, value):
        keyword = (value or "").strip()
        if not keyword:
            return queryset
        return queryset.filter(
            Q(code__icontains=keyword)
            | Q(customer_name_snapshot__icontains=keyword)
            | Q(customer_phone_snapshot__icontains=keyword)
            | Q(customer_tax_code_snapshot__icontains=keyword)
        )


class InvoiceFilter(django_filters.FilterSet):
    status_options = [
        ("OPEN", "Còn phải thu"),
        ("OVERDUE", "Quá hạn"),
        *Invoice.Status.choices,
    ]

    def filter_status(self, queryset, name, value):
        if value in ("OPEN", "OVERDUE"):
            outstanding = queryset.filter(status__in=[Invoice.Status.UNPAID, Invoice.Status.PARTIAL])
            if value == "OVERDUE":
                return outstanding.filter(due_date__lt=timezone.localdate())
            return outstanding
        return queryset.filter(status=value)

    q = django_filters.CharFilter(
        method="filter_search",
        label="Tìm kiếm",
    )
    status = django_filters.ChoiceFilter(
        choices=status_options,
        method="filter_status",
        empty_label="Tất cả trạng thái",
        label="Trạng thái",
    )
    customer = django_filters.ModelChoiceFilter(
        queryset=Customer.objects.order_by("code"),
        empty_label="Tất cả khách hàng",
        label="Khách hàng",
    )
    issue_date_from = django_filters.DateFilter(
        field_name="issue_date",
        lookup_expr="gte",
        label="Từ ngày",
    )
    issue_date_to = django_filters.DateFilter(
        field_name="issue_date",
        lookup_expr="lte",
        label="Đến ngày",
    )

    class Meta:
        model = Invoice
        fields = ["q", "status", "customer", "issue_date_from", "issue_date_to"]

    def filter_search(self, queryset, name, value):
        keyword = (value or "").strip()
        if not keyword:
            return queryset
        return queryset.filter(
            Q(code__icontains=keyword)
            | Q(customer_name_snapshot__icontains=keyword)
            | Q(customer_phone_snapshot__icontains=keyword)
            | Q(customer_tax_code_snapshot__icontains=keyword)
            | Q(source_quote__code__icontains=keyword)
        )


class PaymentFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(
        method="filter_search",
        label="Tìm kiếm",
    )
    customer = django_filters.ModelChoiceFilter(
        field_name="invoice__customer",
        queryset=Customer.objects.order_by("code"),
        empty_label="Tất cả khách hàng",
        label="Khách hàng",
    )
    method = django_filters.ChoiceFilter(
        choices=Payment.Method.choices,
        empty_label="Tất cả phương thức",
        label="Phương thức",
    )
    payment_date_from = django_filters.DateFilter(
        field_name="payment_date",
        lookup_expr="gte",
        label="Từ ngày",
    )
    payment_date_to = django_filters.DateFilter(
        field_name="payment_date",
        lookup_expr="lte",
        label="Đến ngày",
    )

    class Meta:
        model = Payment
        fields = ["q", "customer", "method", "payment_date_from", "payment_date_to"]

    def filter_search(self, queryset, name, value):
        keyword = (value or "").strip()
        if not keyword:
            return queryset
        return queryset.filter(
            Q(invoice__code__icontains=keyword)
            | Q(invoice__customer_name_snapshot__icontains=keyword)
            | Q(collected_by_name__icontains=keyword)
            | Q(receipt_number__icontains=keyword)
            | Q(bank_transaction_code__icontains=keyword)
            | Q(notes__icontains=keyword)
        )
