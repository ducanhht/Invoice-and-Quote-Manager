"""
Lệnh quản trị Django tạo dữ liệu mẫu ban đầu:
- 6 Khách hàng doanh nghiệp / cá nhân Việt Nam thực tế
- 12 Sản phẩm & Dịch vụ phủ đủ 4 mức thuế suất GTGT (0%, 5%, 8%, 10%)

Chạy lệnh: python manage.py seed_data
Lệnh thiết kế theo hướng idempotent (chạy lặp lại nhiều lần không sinh trùng bản ghi).
"""

from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from catalog.models import Customer, Product

SAMPLE_CUSTOMERS = [
    {
        "code": "KH-0001",
        "name": "Công ty TNHH Thương mại & Xây dựng An Phú",
        "tax_code": "0314567891",
        "address": "45 Lê Lợi, Phường Bến Nghé, Quận 1, TP. Hồ Chí Minh",
        "phone": "028 3821 4567",
        "email": "ketoan@anphucons.vn",
        "is_active": True,
    },
    {
        "code": "KH-0002",
        "name": "Công ty Cổ phần Công nghệ Minh Khang",
        "tax_code": "0108923456",
        "address": "Tầng 12, Tòa nhà Keangnam, Phạm Hùng, Quận Nam Từ Liêm, Hà Nội",
        "phone": "024 3795 8899",
        "email": "finance@minhkhangtech.vn",
        "is_active": True,
    },
    {
        "code": "KH-0003",
        "name": "Công ty TNHH Logistics Biển Đông",
        "tax_code": "0401987654",
        "address": "112 Bạch Đằng, Quận Hải Châu, TP. Đà Nẵng",
        "phone": "0236 388 6622",
        "email": "billing@biendonglogistics.vn",
        "is_active": True,
    },
    {
        "code": "KH-0004",
        "name": "Công ty Cổ phần Thực phẩm Sạch Đồng Nai",
        "tax_code": "3603456712",
        "address": "Lô B4, KCN Amata, TP. Biên Hòa, Đồng Nai",
        "phone": "0251 399 4123",
        "email": "muahang@dongnaifood.vn",
        "is_active": True,
    },
    {
        "code": "KH-0005",
        "name": "Công ty TNHH Nội thất & Kiến trúc Tân Đại Phát",
        "tax_code": "3702765432",
        "address": "28 Đại lộ Bình Dương, TP. Thuận An, Bình Dương",
        "phone": "0274 376 5511",
        "email": "contact@tandaiphat.vn",
        "is_active": True,
    },
    {
        "code": "KH-0006",
        "name": "Hộ Kinh doanh Thiết bị Văn phòng Thành Công",
        "tax_code": "8351234567",
        "address": "89 Nguyễn Trãi, Phường 2, Quận 5, TP. Hồ Chí Minh",
        "phone": "0909 456 789",
        "email": "thanhcong.vpp@gmail.com",
        "is_active": False,
    },
]

SAMPLE_PRODUCTS = [
    {
        "sku": "SP-001",
        "name": "Gói Triển khai Phần mềm Quản lý Bán hàng (Cơ bản)",
        "unit": "Gói",
        "unit_price": Decimal("18000000"),
        "default_tax_rate": Decimal("0.00"),
        "description": "Gói cơ bản cho một điểm bán.",
        "is_active": True,
    },
    {
        "sku": "SP-002",
        "name": "Bản quyền Phần mềm Kế toán Doanh nghiệp (1 năm)",
        "unit": "License",
        "unit_price": Decimal("6500000"),
        "default_tax_rate": Decimal("0.00"),
        "description": "Cấp quyền sử dụng 01 năm cho tối đa 05 người dùng kế toán nội bộ.",
        "is_active": True,
    },
    {
        "sku": "SP-003",
        "name": "Dịch vụ Đào tạo & Chuyển giao Quy trình Kế toán số",
        "unit": "Buổi",
        "unit_price": Decimal("3500000"),
        "default_tax_rate": Decimal("5.00"),
        "description": "Đào tạo trực tiếp tại doanh nghiệp hoặc trực tuyến (4 giờ/buổi).",
        "is_active": True,
    },
    {
        "sku": "SP-004",
        "name": "Bộ Tài liệu Hướng dẫn Nghiệp vụ & Biểu mẫu Kế toán",
        "unit": "Bộ",
        "unit_price": Decimal("450000"),
        "default_tax_rate": Decimal("5.00"),
        "description": "Ấn phẩm in màu đóng gáy kèm file biểu mẫu chuẩn Thông tư 200/133.",
        "is_active": True,
    },
    {
        "sku": "SP-005",
        "name": "Dịch vụ Bảo trì & Hỗ trợ Kỹ thuật Hệ thống hàng tháng",
        "unit": "Tháng",
        "unit_price": Decimal("4000000"),
        "default_tax_rate": Decimal("8.00"),
        "description": "Hỗ trợ SLA 4 giờ, sao lưu dữ liệu định kỳ và vá lỗi bảo mật.",
        "is_active": True,
    },
    {
        "sku": "SP-006",
        "name": "Dịch vụ Tư vấn Thiết kế Hệ thống ERP nội bộ",
        "unit": "Giờ",
        "unit_price": Decimal("1200000"),
        "default_tax_rate": Decimal("8.00"),
        "description": "Khảo sát quy trình, phân tích nghiệp vụ và lập tài liệu đặc tả.",
        "is_active": True,
    },
    {
        "sku": "SP-007",
        "name": "Máy in Hóa đơn Nhiệt K80 Cổng LAN/USB",
        "unit": "Chiếc",
        "unit_price": Decimal("1850000"),
        "default_tax_rate": Decimal("8.00"),
        "description": "Tốc độ in 250mm/s, cắt giấy tự động, bảo hành chính hãng 12 tháng.",
        "is_active": True,
    },
    {
        "sku": "SP-008",
        "name": "Máy quét Mã vạch 2D Không dây (QR/Barcode)",
        "unit": "Chiếc",
        "unit_price": Decimal("1350000"),
        "default_tax_rate": Decimal("8.00"),
        "description": "Đọc nhanh mã vạch 1D/2D trên màn hình điện thoại và tem nhãn.",
        "is_active": True,
    },
    {
        "sku": "SP-009",
        "name": "Dịch vụ Lưu trữ Máy chủ Đám mây (Cloud Server 4 vCPU / 8GB RAM)",
        "unit": "Tháng",
        "unit_price": Decimal("2200000"),
        "default_tax_rate": Decimal("10.00"),
        "description": "Ổ cứng NVMe 160GB, băng thông không giới hạn, đặt tại Data Center VN.",
        "is_active": True,
    },
    {
        "sku": "SP-010",
        "name": "Gói Tích hợp Hóa đơn Điện tử & Chữ ký số (API)",
        "unit": "Gói",
        "unit_price": Decimal("9500000"),
        "default_tax_rate": Decimal("10.00"),
        "description": "Kết nối tự động phát hành hóa đơn điện tử với nhà cung cấp chuẩn Tổng cục Thuế.",
        "is_active": True,
    },
    {
        "sku": "SP-011",
        "name": "Giấy in Nhiệt K80x45mm (Thùng 100 cuộn)",
        "unit": "Thùng",
        "unit_price": Decimal("680000"),
        "default_tax_rate": Decimal("10.00"),
        "description": "Giấy nhiệt bọc bạc chống ẩm, mực đậm rõ nét.",
        "is_active": True,
    },
    {
        "sku": "SP-012",
        "name": "Thiết bị Chữ ký số USB Token (Gói cũ ngừng kinh doanh)",
        "unit": "Bộ",
        "unit_price": Decimal("1500000"),
        "default_tax_rate": Decimal("10.00"),
        "description": "Sản phẩm mẫu ở trạng thái ngừng kinh doanh để kiểm thử bộ lọc danh mục.",
        "is_active": False,
    },
]


class Command(BaseCommand):
    help = "Tạo dữ liệu mẫu gồm 6 Khách hàng và 12 Sản phẩm/Dịch vụ (idempotent)."

    @transaction.atomic
    def handle(self, *args, **options):
        customer_created = 0
        customer_updated = 0
        for item in SAMPLE_CUSTOMERS:
            _, created = Customer.objects.update_or_create(
                code=item["code"],
                defaults={
                    "name": item["name"],
                    "tax_code": item["tax_code"],
                    "address": item["address"],
                    "phone": item["phone"],
                    "email": item["email"],
                    "is_active": item["is_active"],
                },
            )
            if created:
                customer_created += 1
            else:
                customer_updated += 1

        product_created = 0
        product_updated = 0
        for item in SAMPLE_PRODUCTS:
            _, created = Product.objects.update_or_create(
                sku=item["sku"],
                defaults={
                    "name": item["name"],
                    "unit": item["unit"],
                    "unit_price": item["unit_price"],
                    "default_tax_rate": item["default_tax_rate"],
                    "description": item["description"],
                    "is_active": item["is_active"],
                },
            )
            if created:
                product_created += 1
            else:
                product_updated += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Đã seed dữ liệu mẫu thành công: "
                f"Khách hàng (+{customer_created} mới, {customer_updated} cập nhật, tổng {Customer.objects.count()}) | "
                f"Sản phẩm (+{product_created} mới, {product_updated} cập nhật, tổng {Product.objects.count()})."
            )
        )
