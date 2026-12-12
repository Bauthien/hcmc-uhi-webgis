# quantri - trang quản trị riêng của WebGIS (/manage/), thay cho Django admin mặc định.
#   roles.py  : 2 vai trò Quản trị viên / Người xem, hàm kiểm tra quyền phía máy chủ
#   models.py : Job (tác vụ chạy nền), IndicatorSetting (bật/tắt chỉ số)
#   jobs.py   : chạy lệnh update_data trong luồng nền, ghi tiến trình vào Job
#   views.py  : các trang: tổng quan + nút cập nhật, tải CSV, chỉ số, tài khoản
