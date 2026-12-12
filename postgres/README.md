# postgres/ – CƠ SỞ DỮ LIỆU

| File | Vai trò |
|---|---|
| `schema.sql` | Tạo các bảng chính (district, grid_cell, observation, forecast, …) |
| `views.sql` | Bảng tổng hợp theo quận `district_month` |
| `ingest_schema.sql` | Bảng phụ cho cập nhật tháng (month_info, ingest_log, forecast_archive) |
| `load_to_postgres.py` | Nạp toàn bộ dữ liệu ban đầu từ `dashboard_data/` (chạy 1 lần) |
