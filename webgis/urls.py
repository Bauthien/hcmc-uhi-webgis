# ==========================================================================================
# FILE: webgis/urls.py   -   BẢNG ĐỊA CHỈ GỐC của cả trang web
# Django đọc file này đầu tiên khi có yêu cầu, rồi chuyển tiếp:
#   /dang-nhap/, /dang-xuat/, /dang-ky/ -> đăng nhập / đăng xuất / đăng ký
#   /manage/...                         -> quantri/urls.py  (trang quản trị)
#   còn lại ("/", "/api/...")           -> dashboard/urls.py (WebGIS + API)
# ==========================================================================================
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path

from dashboard import views as dashboard_views
from quantri import accounts, caidat

urlpatterns = [
    # Đăng nhập/đăng xuất dùng sẵn của Django; giao diện ở quantri/templates/registration/login.html
    path('dang-nhap/', auth_views.LoginView.as_view(redirect_authenticated_user=True), name='login'),
    path('dang-xuat/', auth_views.LogoutView.as_view(), name='logout'),
    path('dang-ky/', accounts.signup, name='signup'),                 # người xem tự đăng ký (để xuất CSV)
    path('branding/logo.png', caidat.site_logo, name='site_logo'),   # logo do admin đổi được (Cài đặt)
    path('manage/', include('quantri.urls')),          # trang quản trị riêng (thay /admin/ mặc định)
    path('', include('dashboard.urls')),
]
# Bật lại /admin/ mặc định của Django chỉ khi đặt biến môi trường ENABLE_DJANGO_ADMIN=1
if settings.ENABLE_DJANGO_ADMIN:                        # tắt mặc định theo yêu cầu GVHD
    urlpatterns.insert(0, path('admin/', admin.site.urls))

# Trang 404 riêng: handler404 dùng khi DEBUG=0; đường dẫn "bắt tất cả" cuối danh sách để cả khi DEBUG=1
# vẫn hiện trang 404 đẹp (thay trang lỗi kỹ thuật của Django). Không bắt /static/ (file tĩnh).
handler404 = 'dashboard.views.not_found'
urlpatterns.append(re_path(r'^(?!static/).*$', dashboard_views.not_found))
