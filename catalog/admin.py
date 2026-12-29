from django.contrib import admin

from catalog.forms import CustomerForm, ProductForm
from catalog.models import Customer, Product


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    form = CustomerForm
    list_display = ("code", "name", "tax_code", "phone", "email", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("code", "name", "tax_code", "phone", "email")
    ordering = ("code",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductForm
    list_display = (
        "sku",
        "name",
        "unit",
        "unit_price",
        "default_discount_percent",
        "default_tax_rate",
        "is_active",
        "created_at",
    )
    list_filter = ("is_active", "default_tax_rate", "unit")
    search_fields = ("sku", "name", "description")
    ordering = ("sku",)
