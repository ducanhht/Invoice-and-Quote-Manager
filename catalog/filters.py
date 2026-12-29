import django_filters
from django.db.models import Q

from catalog.models import Customer, Product, TAX_RATE_CHOICES


class CustomerFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(
        method="filter_search",
        label="Tìm kiếm",
    )
    is_active = django_filters.ChoiceFilter(
        choices=[("true", "Đang hoạt động"), ("false", "Ngừng hoạt động")],
        method="filter_is_active",
        empty_label="Tất cả trạng thái",
        label="Trạng thái",
    )

    class Meta:
        model = Customer
        fields = ["q", "is_active"]

    def filter_search(self, queryset, name, value):
        keyword = (value or "").strip()
        if not keyword:
            return queryset
        return queryset.filter(
            Q(code__icontains=keyword)
            | Q(name__icontains=keyword)
            | Q(tax_code__icontains=keyword)
            | Q(phone__icontains=keyword)
            | Q(email__icontains=keyword)
        )

    def filter_is_active(self, queryset, name, value):
        if value == "true":
            return queryset.filter(is_active=True)
        if value == "false":
            return queryset.filter(is_active=False)
        return queryset


class ProductFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(
        method="filter_search",
        label="Tìm kiếm",
    )
    default_tax_rate = django_filters.ChoiceFilter(
        choices=TAX_RATE_CHOICES,
        empty_label="Tất cả thuế suất",
        label="Thuế suất GTGT",
    )
    is_active = django_filters.ChoiceFilter(
        choices=[("true", "Đang kinh doanh"), ("false", "Ngừng kinh doanh")],
        method="filter_is_active",
        empty_label="Tất cả trạng thái",
        label="Trạng thái",
    )

    class Meta:
        model = Product
        fields = ["q", "default_tax_rate", "is_active"]

    def filter_search(self, queryset, name, value):
        keyword = (value or "").strip()
        if not keyword:
            return queryset
        return queryset.filter(
            Q(sku__icontains=keyword)
            | Q(name__icontains=keyword)
            | Q(unit__icontains=keyword)
            | Q(description__icontains=keyword)
        )

    def filter_is_active(self, queryset, name, value):
        if value == "true":
            return queryset.filter(is_active=True)
        if value == "false":
            return queryset.filter(is_active=False)
        return queryset
