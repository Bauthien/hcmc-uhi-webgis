# FILE: ingest/__init__.py - đánh dấu thư mục ingest là 1 gói Python; danh sách file bên dưới
# ingest - cập nhật dữ liệu theo tháng (nạp tăng dần, làm sạch, sau này: lấy từ GEE, dự báo cuốn chiếu)
#   config.py            : đường dẫn, ngưỡng làm sạch, tên cột
#   build_clean_stats.py : tính 1 lần thống kê làm sạch từ tập huấn luyện 2020-2025
#   clean.py             : làm sạch 1 tháng (không đụng CSDL)
#   load_month.py        : ghi 1 tháng vào PostgreSQL (upsert, làm mới view, meta, nhật ký)
