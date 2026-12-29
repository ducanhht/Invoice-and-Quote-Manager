from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models.deletion import ProtectedError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from config.pagination import paginate
from billing.models import Invoice, Quote
from billing.services import get_dashboard_summary
from catalog.filters import CustomerFilter, ProductFilter
from catalog.forms import CustomerForm, ProductForm
from catalog.models import Customer, Product, TAX_RATE_CHOICES


def _is_htmx(request: HttpRequest) -> bool:
    return request.headers.get("HX-Request") == "true" and request.headers.get("HX-History-Restore-Request") != "true"


@login_required
def home_overview(request: HttpRequest) -> HttpResponse:
    """Trang Tổng quan (Dashboard KPI tài chính, công nợ & chứng từ gần đây)."""
    if not request.user.has_perms(
        ("catalog.view_customer", "catalog.view_product", "billing.view_quote", "billing.view_invoice", "billing.view_payment")
    ):
        return render(request, "home_access.html", {"active_nav": "home"})
    summary = get_dashboard_summary()
    context = {
        "active_nav": "home",
        "total_customers": Customer.objects.count(),
        "active_customers": Customer.objects.filter(is_active=True).count(),
        "total_products": Product.objects.count(),
        "active_products": Product.objects.filter(is_active=True).count(),
        "total_quotes": summary["total_quotes_count"],
        "draft_sent_quotes": summary["draft_sent_quotes_count"],
        "total_invoices": summary["total_invoices_count"],
        "summary": summary,
        "recent_invoices": Invoice.objects.select_related("customer").all()[:6],
        "recent_quotes": Quote.objects.select_related("customer").all()[:6],
    }
    return render(request, "home.html", context)


# ==============================================================================
# QUẢN LÝ KHÁCH HÀNG (CUSTOMER CRUD)
# ==============================================================================


def customer_list(request: HttpRequest) -> HttpResponse:
    queryset = Customer.objects.all()
    customer_filter = CustomerFilter(request.GET, queryset=queryset)
    customers = paginate(request, customer_filter.qs)

    context = {
        "active_nav": "customers",
        "filter": customer_filter,
        "customers": customers,
        "total_count": Customer.objects.count(),
        "active_count": Customer.objects.filter(is_active=True).count(),
        "filtered_count": customers.paginator.count,
        "query_q": request.GET.get("q", ""),
        "query_is_active": request.GET.get("is_active", ""),
    }
    if _is_htmx(request):
        return render(request, "catalog/partials/customer_table.html", context)
    return render(request, "catalog/customer_list.html", context)


def customer_create(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        form = CustomerForm(request.POST)
        if form.is_valid():
            customer = form.save()
            messages.success(
                request,
                f"Đã thêm khách hàng '{customer.code} - {customer.name}' thành công.",
            )
            return redirect("catalog:customer_list")
    else:
        form = CustomerForm()

    return render(
        request,
        "catalog/customer_form.html",
        {
            "active_nav": "customers",
            "form": form,
            "is_edit": False,
            "page_title": "Thêm Khách hàng mới",
        },
    )


def customer_update(request: HttpRequest, pk: int) -> HttpResponse:
    customer = get_object_or_404(Customer, pk=pk)
    if request.method == "POST":
        form = CustomerForm(request.POST, instance=customer)
        if form.is_valid():
            customer = form.save()
            messages.success(
                request,
                f"Đã cập nhật thông tin khách hàng '{customer.code} - {customer.name}'.",
            )
            return redirect("catalog:customer_list")
    else:
        form = CustomerForm(instance=customer)

    return render(
        request,
        "catalog/customer_form.html",
        {
            "active_nav": "customers",
            "form": form,
            "customer": customer,
            "is_edit": True,
            "page_title": f"Cập nhật Khách hàng {customer.code}",
        },
    )


@require_POST
def customer_toggle_active(request: HttpRequest, pk: int) -> HttpResponse:
    customer = get_object_or_404(Customer, pk=pk)
    customer.is_active = not customer.is_active
    customer.save(update_fields=["is_active", "updated_at"])
    status_label = "Đang hoạt động" if customer.is_active else "Ngừng hoạt động"
    messages.info(
        request,
        f"Đã chuyển khách hàng '{customer.code}' sang trạng thái: {status_label}.",
    )
    return redirect("catalog:customer_list")


@require_POST
def customer_delete(request: HttpRequest, pk: int) -> HttpResponse:
    customer = get_object_or_404(Customer, pk=pk)
    display_name = f"{customer.code} - {customer.name}"
    try:
        customer.delete()
        messages.success(request, f"Đã xóa khách hàng '{display_name}'.")
    except ProtectedError:
        messages.error(
            request,
            f"Không thể xóa khách hàng '{display_name}' vì đã phát sinh Báo giá hoặc Phiếu bán hàng. "
            "Hãy chuyển sang trạng thái 'Ngừng hoạt động' để bảo toàn dữ liệu kế toán.",
        )
    return redirect("catalog:customer_list")


# ==============================================================================
# QUẢN LÝ SẢN PHẨM / DỊCH VỤ (PRODUCT CRUD)
# ==============================================================================


def product_list(request: HttpRequest) -> HttpResponse:
    queryset = Product.objects.all()
    product_filter = ProductFilter(request.GET, queryset=queryset)
    products = paginate(request, product_filter.qs)

    context = {
        "active_nav": "products",
        "filter": product_filter,
        "products": products,
        "tax_rate_choices": TAX_RATE_CHOICES,
        "total_count": Product.objects.count(),
        "active_count": Product.objects.filter(is_active=True).count(),
        "filtered_count": products.paginator.count,
        "query_q": request.GET.get("q", ""),
        "query_tax_rate": request.GET.get("default_tax_rate", ""),
        "query_is_active": request.GET.get("is_active", ""),
    }
    if _is_htmx(request):
        return render(request, "catalog/partials/product_table.html", context)
    return render(request, "catalog/product_list.html", context)


def product_create(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        form = ProductForm(request.POST)
        if form.is_valid():
            product = form.save()
            messages.success(
                request,
                f"Đã thêm sản phẩm/dịch vụ '{product.sku} - {product.name}' thành công.",
            )
            return redirect("catalog:product_list")
    else:
        form = ProductForm()

    return render(
        request,
        "catalog/product_form.html",
        {
            "active_nav": "products",
            "form": form,
            "is_edit": False,
            "page_title": "Thêm Sản phẩm / Dịch vụ mới",
        },
    )


def product_update(request: HttpRequest, pk: int) -> HttpResponse:
    product = get_object_or_404(Product, pk=pk)
    if request.method == "POST":
        form = ProductForm(request.POST, instance=product)
        if form.is_valid():
            product = form.save()
            messages.success(
                request,
                f"Đã cập nhật sản phẩm/dịch vụ '{product.sku} - {product.name}'.",
            )
            return redirect("catalog:product_list")
    else:
        form = ProductForm(instance=product)

    return render(
        request,
        "catalog/product_form.html",
        {
            "active_nav": "products",
            "form": form,
            "product": product,
            "is_edit": True,
            "page_title": f"Cập nhật Sản phẩm {product.sku}",
        },
    )


@require_POST
def product_toggle_active(request: HttpRequest, pk: int) -> HttpResponse:
    product = get_object_or_404(Product, pk=pk)
    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])
    status_label = "Đang kinh doanh" if product.is_active else "Ngừng kinh doanh"
    messages.info(
        request,
        f"Đã chuyển sản phẩm '{product.sku}' sang trạng thái: {status_label}.",
    )
    return redirect("catalog:product_list")


@require_POST
def product_delete(request: HttpRequest, pk: int) -> HttpResponse:
    product = get_object_or_404(Product, pk=pk)
    display_name = f"{product.sku} - {product.name}"
    try:
        product.delete()
        messages.success(request, f"Đã xóa sản phẩm '{display_name}'.")
    except ProtectedError:
        messages.error(
            request,
            f"Không thể xóa sản phẩm '{display_name}' vì đã xuất hiện trong Báo giá hoặc Phiếu bán hàng. "
            "Hãy chuyển sang trạng thái 'Ngừng kinh doanh' để bảo toàn lịch sử chứng từ.",
        )
    return redirect("catalog:product_list")
