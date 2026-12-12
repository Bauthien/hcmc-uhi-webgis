# ==========================================================================================
# FILE: quantri/urls.py   -   BẢNG ĐỊA CHỈ trang quản trị /manage/... (chỉ Quản trị viên vào được)
# ==========================================================================================
from django.urls import path

from . import caidat, views

app_name = 'quantri'
urlpatterns = [
    # /manage/               -> Tổng quan (các nút cập nhật dữ liệu)
    path('', views.dashboard, name='dashboard'),
    # /manage/run/<loại>/    -> bấm nút chạy tác vụ (fetch, next, all, forecast, train, reset...) -> views.run -> jobs.start_job
    path('run/<str:kind>/', views.run, name='run'),
    # Xem tiến trình / dừng tác vụ, trạng thái kết nối Google Earth Engine
    path('jobs/<int:pk>/', views.job_status, name='job_status'),
    path('jobs/<int:pk>/cancel/', views.job_cancel, name='job_cancel'),
    path('gee-status/', views.gee_status, name='gee_status'),
    # Dự báo theo yêu cầu, Nhập CSV, Gắn/gỡ chỉ số ([SUA-CHI-SO] /manage/indicators/), Quản lý tài khoản
    path('forecast/', views.forecast, name='forecast'),
    path('upload/', views.upload, name='upload'),
    path('indicators/', views.indicators, name='indicators'),
    path('users/', views.users, name='users'),
    path('users/<int:pk>/', views.user_action, name='user_action'),
    # Cài đặt (hồ sơ, đổi mật khẩu, tên web, logo) và ảnh đại diện
    path('settings/', caidat.settings_page, name='settings'),
    path('avatar/<int:user_id>.png', caidat.avatar, name='avatar'),
]
