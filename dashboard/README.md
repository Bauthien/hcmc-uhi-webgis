# dashboard/ – TRANG WEBGIS CHO NGƯỜI XEM

| File | Vai trò |
|---|---|
| `api.py` | Các API trả JSON + **danh sách chỉ số `INDICATORS`** + xuất CSV |
| `views.py` | Trang chủ `/` và trang lỗi 404 |
| `urls.py` | Bảng địa chỉ: `/`, `/api/...` |
| `ai_assistant.py` | Trợ lý AI (máy chủ) |
| `models.py`, `admin.py` | Mô tả bảng CSDL (Django chỉ đọc) |
| `templates/dashboard/index.html` | Khung HTML trang WebGIS |
| `templates/404.html` | Trang lỗi 404 |
| `static/dashboard/app.js` | **Giao diện**: bản đồ, biểu đồ, bảng, màu, ngưỡng |
| `static/dashboard/app.css` | Màu sắc, bố cục |
| `static/dashboard/ai-assistant.js` | Khung chat trợ lý AI |
| `static/dashboard/vendor/` | Thư viện Leaflet, Chart.js (không sửa) |
| `static/branding/` | Logo, biểu tượng mặc định |
| `management/commands/update_data.py` | **Lệnh lõi cập nhật dữ liệu tháng** |
| `management/commands/check_api.py` | Tự kiểm tra API + phân quyền |

Sổ tay "muốn sửa X thì sửa ở đâu": [../docs/BAN_DO_CODE.md](../docs/BAN_DO_CODE.md)
