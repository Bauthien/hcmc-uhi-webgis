# WebGIS môi trường TP.HCM (Django + PostgreSQL/PostGIS)

Trực quan hóa và dự báo 10 chỉ số (LST, NDVI, NDBI, TVDI, UTFVI, NO₂, CO, AOD, T2M, lượng mưa) trên lưới 1 km
(1.981 ô, 22 quận/huyện). Dữ liệu vệ tinh xử lý trên Google Earth Engine; mô hình XGBoost so với đường cơ sở khí hậu.

- **Lịch sử cố định 01/2020–12/2025:** dùng huấn luyện.
- **Từ 01/2026:** quản trị viên cập nhật từng tháng (nút bấm, CSV, lịch tự động).
- **Dự báo cuốn chiếu đến 12/2027:** 1–4 tháng tới dùng XGBoost, xa hơn dùng khí hậu (độ tin cậy thấp). Khi có số thật, hệ thống tự kiểm định rồi dự báo lại.

📘 **Hướng dẫn sử dụng đầy đủ, cơ chế, bản đồ code, câu hỏi hội đồng: [docs/HUONG_DAN_SU_DUNG.md](docs/HUONG_DAN_SU_DUNG.md)**

🧭 **Sổ tay sửa code ("muốn xoá chỉ số LST / đổi màu / ẩn tab… thì sửa ở file nào, dòng nào"): [docs/BAN_DO_CODE.md](docs/BAN_DO_CODE.md)**
Mỗi thư mục có `README.md` riêng; mỗi file code có khối chú thích đầu file (`FILE / Vai trò / MỤC LỤC`).

## Cấu trúc thư mục

```
uhi_webgis_django/
│
├── 🌐 GIAO DIỆN & API (người xem)
│   └── dashboard/            api.py (API, xuất CSV) · ai_assistant.py · views.py
│       ├── templates/        index.html (trang WebGIS)
│       ├── static/           app.js (bản đồ, biểu đồ, time-lapse) · app.css · vendor/ (Leaflet, Chart.js)
│       └── management/commands/
│           ├── update_data.py   ★ LỆNH LÕI: lấy dữ liệu → làm sạch → ghi CSDL → kiểm định → dự báo
│           └── check_api.py     tự kiểm tra toàn hệ thống (API + phân quyền)
│
├── 🔐 QUẢN TRỊ & PHÂN QUYỀN
│   └── quantri/              views.py (5 trang /manage/) · jobs.py (chạy nền) · roles.py (vai trò)
│                             accounts.py (đăng ký) · templates/ · management/commands/create_account.py
│
├── 🛰 DỮ LIỆU & DỰ BÁO (xử lý phía máy chủ)
│   ├── ingest/               gee_fetch.py (tự lấy từ GEE) · clean.py (làm sạch) · load_month.py (ghi CSDL)
│   │                         forecast_service.py (dự báo, kiểm định) · config.py (ngưỡng, mốc thời gian)
│   ├── pipeline.py           dùng chung với Colab: đặc trưng, huấn luyện XGBoost
│   └── models/               forecast/ (40 mô hình) · clean_stats_* (thống kê làm sạch đóng băng)
│
├── 🗄 CƠ SỞ DỮ LIỆU
│   ├── postgres/             schema.sql · views.sql · ingest_schema.sql · load_to_postgres.py
│   └── dashboard_data/       dữ liệu gốc từ Colab để khởi tạo CSDL
│
├── ⚙ CẤU HÌNH & VẬN HÀNH
│   ├── webgis/               settings.py (CSDL, phân quyền) · urls.py (đường dẫn)
│   ├── scripts/              khoi_tao_csdl.bat · cap_nhat_hang_thang.bat (lịch tự động)
│   ├── manage.py · requirements.txt
│
├── 📓 COLAB (xây dựng mô hình, tham khảo)
│   └── colab/                02_Monthly_Data.ipynb (GEE, làm sạch, mô hình) · cell22b_weather.py
│
├── 📘 TÀI LIỆU
│   ├── README.md · docs/HUONG_DAN_SU_DUNG.md
│   └── docs/noi_bo/          tài liệu bàn giao cá nhân (không đưa lên git)
│
├── 📦 data/   (không đưa lên git)  raw/monthly/GRID_*.csv · raw/monthly_win/WIN_*.csv · boundary/CELLS_1km.csv
│                                   processed/dataset_monthly_final.csv · uploads/ (file admin tải lên)
├── 📊 outputs/ (không đưa lên git) bang_ket_qua/ · hinh_bao_cao/ · hinh_webgis/  (kết quả Colab cho báo cáo)
└── luu_tru/                  app_streamlit_cu.py: bản mẫu Streamlit cũ (KHÔNG dùng trong hệ thống Django)
```

## Cách chạy (Windows, PowerShell)

1. PostgreSQL 16+ có PostGIS. Mật khẩu để trong `%APPDATA%\postgresql\pgpass.conf` hoặc biến `DB_PASSWORD` / `PGPASSWORD`.
2. Tạo database UTF8 `env_hcm`, rồi:
   ```powershell
   py -3.13 -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   scripts\khoi_tao_csdl.bat                       # nạp dữ liệu, migrate, mô hình, dự báo, tự kiểm tra
   .venv\Scripts\python.exe manage.py create_account admin --role admin
   .venv\Scripts\python.exe manage.py runserver
   ```
3. Mở http://127.0.0.1:8000/
   - Người xem không cần đăng nhập. Muốn xuất CSV thì phải đăng ký hoặc đăng nhập.
   - Quản trị viên đăng nhập rồi bấm **⚙ Quản trị**.

Biến môi trường tùy chọn:
- `DB_NAME` (mặc định `env_hcm`), `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`
- `DJANGO_SECRET_KEY`, `DJANGO_DEBUG` (`0` khi triển khai)
- `WEBGIS_REQUIRE_LOGIN` (`1` = bắt đăng nhập mới xem được)
- `ENABLE_DJANGO_ADMIN` (`1` = bật lại `/admin/` để gỡ lỗi)

## API

| Endpoint | Nội dung |
|---|---|
| `/api/health/` | phiên bản PostGIS, số dòng các bảng |
| `/api/meta/` | chỉ số đang bật, tháng lịch sử, tháng dự báo, mốc huấn luyện, quận |
| `/api/cells/`, `/api/districts/` | GeoJSON ô lưới và quận |
| `/api/values/?mode=history\|forecast&indicator=&month=YYYY-MM[&view=forecast\|climatology\|diff][&observed_only=1]` | giá trị theo ô (kèm tầm, phương pháp, cờ thiếu ERA5) |
| `/api/series/?indicator=&district=all\|id` | chuỗi theo tháng (Landsat: chỉ ô quan sát thật) |
| `/api/forecast/?indicator=&district=` | dự báo (XGBoost/khí hậu), khoảng dự báo, khí hậu, độ tin cậy |
| `/api/validation/?indicator=&district=` | kiểm định tự động: thực tế, mô hình, khí hậu; RMSE, MAE, R² |
| `/api/ranking/?mode=&indicator=&month=[&view=]` | xếp hạng quận |
| `/api/locate/?lon=&lat=` | quận chứa điểm (`ST_Contains`) |
| `/api/export/?mode=&indicator=&month=&district=[&view=]` | **xuất CSV, bắt buộc đăng nhập** (401 nếu chưa) |
| `/api/ai-assistant/` (POST) | trợ lý AI |

Tham số sai trả mã 400 kèm thông báo.
