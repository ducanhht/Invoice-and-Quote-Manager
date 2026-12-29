from django.urls import path

from catalog import views
from config.access import require_permissions

app_name = "catalog"

urlpatterns = [
    # Khách hàng
    path("customers/", require_permissions(views.customer_list, "catalog.view_customer"), name="customer_list"),
    path(
        "customers/create/",
        require_permissions(views.customer_create, "catalog.view_customer", "catalog.add_customer"),
        name="customer_create",
    ),
    path(
        "customers/<int:pk>/edit/",
        require_permissions(views.customer_update, "catalog.view_customer", "catalog.change_customer"),
        name="customer_update",
    ),
    path(
        "customers/<int:pk>/toggle-active/",
        require_permissions(views.customer_toggle_active, "catalog.view_customer", "catalog.change_customer"),
        name="customer_toggle_active",
    ),
    path(
        "customers/<int:pk>/delete/",
        require_permissions(views.customer_delete, "catalog.view_customer", "catalog.delete_customer"),
        name="customer_delete",
    ),
    # Sản phẩm / Dịch vụ
    path("products/", require_permissions(views.product_list, "catalog.view_product"), name="product_list"),
    path(
        "products/create/",
        require_permissions(views.product_create, "catalog.view_product", "catalog.add_product"),
        name="product_create",
    ),
    path(
        "products/<int:pk>/edit/",
        require_permissions(views.product_update, "catalog.view_product", "catalog.change_product"),
        name="product_update",
    ),
    path(
        "products/<int:pk>/toggle-active/",
        require_permissions(views.product_toggle_active, "catalog.view_product", "catalog.change_product"),
        name="product_toggle_active",
    ),
    path(
        "products/<int:pk>/delete/",
        require_permissions(views.product_delete, "catalog.view_product", "catalog.delete_product"),
        name="product_delete",
    ),
]
