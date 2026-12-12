# Dữ liệu mẫu – nạp thủ công trên trang "Nhập dữ liệu CSV"

Đây là **dữ liệu vệ tinh thật** của TP.HCM, tháng 01 → 06/2026: mỗi file là 1 tháng, 1.982 dòng (1.981 ô lưới 1 km + 1 ô
"Unknown" nằm ngoài ranh giới, hệ thống tự bỏ). File được xuất từ Google Earth Engine bằng notebook
`colab/02_Monthly_Data.ipynb` (Cell 4). Hệ thống cũng tự tạo được file y hệt bằng nút 🛰 hoặc lệnh
`python manage.py update_data --gee-download 2026-05` (đã kiểm chứng tháng 05/2026 trùng 100% với file Colab).

| Cột | Ý nghĩa | Nguồn |
|---|---|---|
| `cell_id`, `lon`, `lat`, `district` | mã ô, tọa độ tâm ô, quận/huyện | lưới 1 km |
| `year`, `month` | tháng của dữ liệu (phải khớp tháng chọn khi nạp) | |
| `n_landsat`, `cloud_thr` | số cảnh Landsat dùng, ngưỡng mây (%) | Landsat 8/9 |
| `LST` | nhiệt độ bề mặt (°C) | Landsat 8/9 |
| `NDVI`, `NDBI` | chỉ số thực vật, chỉ số xây dựng | Landsat 8/9 |
| `TVDI`, `UTFVI` | chỉ số hạn khô, chỉ số sinh thái nhiệt | tính từ LST, NDVI |
| `NO2`, `CO`, `AER_AI` | cột NO₂ (µmol/m²), cột CO (mmol/m²), chỉ số sol khí hấp thụ | Sentinel-5P |
| `AOD` | độ dày quang học sol khí | MODIS MAIAC |
| `T2M`, `RH`, `PRECIP`, `WIND` | nhiệt độ không khí (°C), độ ẩm (%), lượng mưa (mm/tháng), gió (m/s) | ERA5-Land |

**Cách dùng khi demo** (CSDL đang ở 12/2025):
1. Quản trị → *Nhập dữ liệu CSV* → Tháng **2026-01**, chọn `GRID_2026_01.csv` → **Kiểm tra file** → **Nạp file này vào hệ thống**.
2. Lặp lại lần lượt 02, 03, … (phải đúng thứ tự tháng).
3. Thử nạp **sai** để hội đồng thấy hệ thống chặn: chọn tháng 2026-04 nhưng tải `GRID_2026_01.csv` → báo "File GRID ghi tháng 1 nhưng đang nạp 04/2026";
   hoặc nạp `GRID_2026_06.csv` khi CSDL mới đến 12/2025 → báo "Phải nạp lần lượt: tháng tiếp theo là 01/2026".

Các tháng 07, 08/2026 mây nhiều (cần thêm file ảnh ghép `WIN_*.csv`), nên mẫu chỉ để 01–06 cho dễ demo.
