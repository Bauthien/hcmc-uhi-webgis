# ==========================================================================================
# FILE: dashboard/urls.py   -   BẢNG ĐỊA CHỈ của app WebGIS: đường dẫn -> hàm xử lý
# Muốn tắt 1 API: thêm # trước dòng path tương ứng (lưu ý app.js đang gọi API đó thì giao diện sẽ báo lỗi).
# ==========================================================================================
from django.urls import path

from . import ai_assistant, api, views

urlpatterns = [
    # Trang chủ WebGIS -> views.index
    path('', views.index, name='index'),
    # Các API JSON -> hàm cùng tên trong api.py (app.js gọi các địa chỉ này)
    path('api/health/', api.health),
    path('api/meta/', api.meta),
    path('api/cells/', api.cells),
    path('api/districts/', api.district_shapes),
    path('api/values/', api.values),
    path('api/series/', api.series),
    path('api/forecast/', api.forecast),
    path('api/validation/', api.validation),
    path('api/ranking/', api.ranking),
    path('api/locate/', api.locate),
    path('api/export/', api.export_csv),            # xuất CSV: bắt buộc đăng nhập
    # Trợ lý AI (khung chat góc phải) -> ai_assistant.py
    path('api/ai-assistant/', ai_assistant.ai_assistant),
]
