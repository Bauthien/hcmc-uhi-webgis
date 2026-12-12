# quantri/ – TRANG QUẢN TRỊ `/manage/`, ĐĂNG NHẬP, PHÂN QUYỀN

| File | Vai trò |
|---|---|
| `views.py` | Các trang: Tổng quan, Dự báo theo yêu cầu, Nhập CSV, **Gắn/gỡ chỉ số**, Tài khoản |
| `caidat.py` | Trang Cài đặt (hồ sơ, mật khẩu, tên web, logo) |
| `accounts.py` | Trang Đăng ký `/dang-ky/` |
| `roles.py` | 2 vai trò (Quản trị viên, Người xem), `@admin_required` |
| `jobs.py` | Chạy lệnh `update_data` trong luồng nền khi admin bấm nút |
| `models.py` | Bảng: Job (tác vụ), IndicatorSetting (bật/tắt chỉ số), SiteSetting, Profile |
| `context.py` | Biến dùng chung cho mọi template (tên web, logo, vai trò) |
| `urls.py` | Bảng địa chỉ `/manage/...` |
| `templates/quantri/` | Giao diện các trang quản trị (`base.html` = khung chung + menu trái) |
| `templates/registration/` | Trang Đăng nhập, Đăng ký |
| `static/quantri/quantri.css` | Giao diện trang quản trị |
| `migrations/` | Do Django tự sinh (không sửa tay) |
| `management/commands/create_account.py` | Tạo tài khoản từ dòng lệnh |
