# ingest/ – XỬ LÝ DỮ LIỆU THÁNG MỚI + DỰ BÁO (chạy ở máy chủ)

Thứ tự 1 lần cập nhật: `gee_fetch.py` (lấy vệ tinh) → `clean.py` (làm sạch) → `load_month.py` (ghi CSDL) → `forecast_service.py` (kiểm định + dự báo lại).
Tất cả được gọi bởi `dashboard/management/commands/update_data.py`.

| File | Vai trò |
|---|---|
| `config.py` | **Hằng số**: đường dẫn, chỉ số dự báo, tháng dự báo xa nhất, ngưỡng làm sạch |
| `gee_fetch.py` | Tự lấy dữ liệu từ Google Earth Engine |
| `clean.py` | Làm sạch 1 tháng |
| `load_month.py` | Ghi tăng dần vào PostgreSQL, nhật ký |
| `forecast_service.py` | Huấn luyện, dự báo cuốn chiếu, kiểm định (dùng `../pipeline.py`) |
| `build_clean_stats.py` | Chạy 1 lần: tính thống kê làm sạch |
