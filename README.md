# Invoice and Quote Manager

Ứng dụng Django quản lý khách hàng, sản phẩm, báo giá, phiếu bán hàng nội bộ và các đợt thu tiền bằng VND.

## Chức năng

- Quản lý và tra cứu khách hàng, sản phẩm, dịch vụ.
- Lập báo giá, đánh dấu đã gửi và chuyển thành phiếu bán hàng.
- Lập phiếu trực tiếp hoặc từ báo giá, phát hành và theo dõi trạng thái.
- Ghi nhận thu tiền mặt hoặc chuyển khoản, theo dõi công nợ.
- Xem tổng quan, lọc danh sách, in A4 và xuất PDF.
- Sao lưu SQLite và quản lý tài khoản bằng Django Admin.

Phiếu bán hàng là chứng từ nội bộ, không thay thế hóa đơn điện tử.

## Cài đặt trên Windows

Cài Python 3.13 hoặc phiên bản Python tương thích với Django 5, sau đó mở PowerShell tại thư mục dự án.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver 8001
~~~

Mở http://127.0.0.1:8001/ và đăng nhập bằng tài khoản vừa tạo.

Trên macOS hoặc Linux, dùng `.venv/bin/python` thay cho `.\.venv\Scripts\python.exe`.

### Dữ liệu mẫu

Sau khi chạy migration, có thể tạo dữ liệu danh mục mẫu bằng lệnh

~~~powershell
.\.venv\Scripts\python.exe manage.py seed_data
~~~

Lệnh này cập nhật các mục có mã trùng. Chỉ sử dụng trên cơ sở dữ liệu thử nghiệm.

### Kiểm thử

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
~~~

### Sao lưu SQLite

~~~powershell
.\.venv\Scripts\python.exe manage.py backup_sqlite
~~~

Bản sao được lưu trong `backups/` theo cấu hình mặc định. Cơ sở dữ liệu SQLite và bản sao được tạo tại máy chạy ứng dụng.

## Cấu trúc

- `catalog/` quản lý khách hàng và sản phẩm.
- `billing/` quản lý báo giá, phiếu bán hàng, thanh toán và tính tiền.
- `config/` chứa cấu hình Django và định tuyến chính.
- `templates/` và `static/` chứa giao diện.
- `tests/` chứa kiểm thử tự động.
- Các thư mục `migrations/` lưu lịch sử cấu trúc cơ sở dữ liệu cần cho lệnh `migrate`.
