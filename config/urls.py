from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from catalog.views import home_overview

admin.site.site_header = "Invoice & Quote Manager — Quản trị Hệ thống"
admin.site.site_title = "Quản trị Phiếu bán hàng & Báo giá"
admin.site.index_title = "Bảng điều khiển dữ liệu kế toán"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", home_overview, name="home"),
    path("catalog/", include("catalog.urls")),
    path("billing/", include("billing.urls")),
]
