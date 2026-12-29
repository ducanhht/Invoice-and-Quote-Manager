from django.urls import path

from billing import views
from config.access import require_permissions

app_name = "billing"

urlpatterns = [
    # Báo giá
    path("quotes/", require_permissions(views.quote_list, "billing.view_quote"), name="quote_list"),
    path(
        "quotes/create/",
        require_permissions(views.quote_create, "billing.view_quote", "billing.add_quote"),
        name="quote_create",
    ),
    path(
        "quotes/vn-words/",
        require_permissions(views.quote_vn_words, "billing.view_quote"),
        name="quote_vn_words",
    ),
    path("quotes/<int:pk>/", require_permissions(views.quote_detail, "billing.view_quote"), name="quote_detail"),
    path(
        "quotes/<int:pk>/edit/",
        require_permissions(views.quote_update, "billing.view_quote", "billing.change_quote"),
        name="quote_update",
    ),
    path(
        "quotes/<int:pk>/transition/",
        require_permissions(views.quote_transition, "billing.view_quote", "billing.change_quote"),
        name="quote_transition",
    ),
    path(
        "quotes/<int:pk>/convert-to-invoice/",
        require_permissions(views.quote_convert_to_invoice, "billing.change_quote", "billing.add_invoice", "billing.view_invoice"),
        name="quote_convert_to_invoice",
    ),
    path(
        "quotes/<int:pk>/delete/",
        require_permissions(views.quote_delete, "billing.view_quote", "billing.delete_quote"),
        name="quote_delete",
    ),
    path("quotes/<int:pk>/pdf/", require_permissions(views.quote_pdf, "billing.view_quote"), name="quote_pdf"),
    path(
        "quotes/<int:pk>/print/",
        require_permissions(views.quote_print, "billing.view_quote"),
        name="quote_print",
    ),
    path(
        "invoices/vn-words/",
        require_permissions(views.quote_vn_words, "billing.view_invoice"),
        name="invoice_vn_words",
    ),
    # Hóa đơn
    path("invoices/", require_permissions(views.invoice_list, "billing.view_invoice"), name="invoice_list"),
    path(
        "invoices/create/",
        require_permissions(views.invoice_create, "billing.view_invoice", "billing.add_invoice"),
        name="invoice_create",
    ),
    path(
        "invoices/<int:pk>/",
        require_permissions(views.invoice_detail, "billing.view_invoice"),
        name="invoice_detail",
    ),
    path(
        "invoices/<int:pk>/edit/",
        require_permissions(views.invoice_update, "billing.view_invoice", "billing.change_invoice"),
        name="invoice_update",
    ),
    path(
        "invoices/<int:pk>/issue/",
        require_permissions(views.invoice_issue, "billing.view_invoice", "billing.change_invoice"),
        name="invoice_issue",
    ),
    path(
        "invoices/<int:pk>/cancel/",
        require_permissions(views.invoice_cancel, "billing.view_invoice", "billing.change_invoice"),
        name="invoice_cancel",
    ),
    path(
        "invoices/<int:pk>/delete/",
        require_permissions(views.invoice_delete, "billing.view_invoice", "billing.delete_invoice"),
        name="invoice_delete",
    ),
    path(
        "invoices/<int:pk>/pdf/",
        require_permissions(views.invoice_pdf, "billing.view_invoice"),
        name="invoice_pdf",
    ),
    path(
        "invoices/<int:pk>/print/",
        require_permissions(views.invoice_print, "billing.view_invoice"),
        name="invoice_print",
    ),
    path(
        "invoices/<int:pk>/payments/add/",
        require_permissions(views.invoice_add_payment, "billing.view_invoice", "billing.add_payment"),
        name="invoice_add_payment",
    ),
    # Thanh toán & Công nợ
    path(
        "payments/",
        require_permissions(views.payment_list, "billing.view_payment", "billing.view_invoice"),
        name="payment_list",
    ),
]
