# ==========================================================================================
# FILE: webgis/settings.py   -   CẤU HÌNH CHUNG của Django (CSDL, app, phân quyền, ngôn ngữ, file tĩnh)
# ==========================================================================================
# settings.py - cấu hình Django cho WebGIS môi trường TP.HCM
# Kết nối PostgreSQL qua biến môi trường; nếu không đặt DB_PASSWORD/PGPASSWORD thì
# thư viện libpq tự đọc mật khẩu từ %APPDATA%\postgresql\pgpass.conf.
import os
from pathlib import Path

# Thư mục gốc dự án (thư mục chứa manage.py)
BASE_DIR = Path(__file__).resolve().parent.parent

# Khóa bí mật, chế độ gỡ lỗi (DEBUG=1 khi chạy thử), các tên miền được phép truy cập
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'dev-only-khong-dung-khi-trien-khai-that')
DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'
ALLOWED_HOSTS = os.environ.get('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')

# Các 'app' của dự án: quantri (trang quản trị), dashboard (WebGIS). Các dòng django.contrib.* là có sẵn của Django
INSTALLED_APPS = [
    'quantri',                      # trang quản trị riêng /manage/ (đặt trước để dùng mẫu đăng nhập riêng)
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'dashboard',
]

# Các lớp xử lý chạy cho MỌI yêu cầu (nén gzip, bảo mật, phiên, CSRF, đăng nhập...)
MIDDLEWARE = [
    'django.middleware.gzip.GZipMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# ---- Phân quyền (xem quantri/roles.py) ----
# WEBGIS_REQUIRE_LOGIN=0 (mặc định): WebGIS công khai, người xem KHÔNG cần đăng nhập;
#   chỉ /manage/ (cập nhật dữ liệu, tài khoản, chỉ số) cần đăng nhập bằng tài khoản Quản trị viên.
# WEBGIS_REQUIRE_LOGIN=1: phải đăng nhập mới xem được WebGIS và API (tài khoản Người xem hoặc Quản trị viên).
WEBGIS_REQUIRE_LOGIN = os.environ.get('WEBGIS_REQUIRE_LOGIN', '0') == '1'
if WEBGIS_REQUIRE_LOGIN:
    MIDDLEWARE.append('django.contrib.auth.middleware.LoginRequiredMiddleware')   # Django >= 5.1
# Giao diện /admin/ mặc định của Django đã thay bằng /manage/; chỉ bật lại khi cần gỡ lỗi (superuser)
ENABLE_DJANGO_ADMIN = os.environ.get('ENABLE_DJANGO_ADMIN', '0') == '1'
# Tên trang đăng nhập, trang chuyển tới sau khi đăng nhập/đăng xuất
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'index'
LOGOUT_REDIRECT_URL = 'login'
SESSION_COOKIE_AGE = 8 * 3600       # phiên đăng nhập 8 giờ
SESSION_COOKIE_HTTPONLY = True
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

# Máy chủ ảnh nền OpenStreetMap từ chối yêu cầu không có Referer; mặc định của Django là 'same-origin'
# (không gửi Referer sang trang khác) nên nền bản đồ bị chặn. Chỉ gửi tên miền, không gửi đường dẫn.
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# File bảng địa chỉ gốc
ROOT_URLCONF = 'webgis.urls'

# Django tự tìm template trong thư mục templates/ của mỗi app (APP_DIRS=True)
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'quantri.context.roles',            # is_admin_user, user_role cho template
            ],
        },
    },
]

WSGI_APPLICATION = 'webgis.wsgi.application'

# [SUA-CSDL] Kết nối PostgreSQL: CSDL env_hcm, người dùng postgres, máy localhost:5432
# (đổi bằng biến môi trường DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT)
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('DB_NAME', 'env_hcm'),
        'USER': os.environ.get('DB_USER', 'postgres'),
        'PASSWORD': os.environ.get('DB_PASSWORD', os.environ.get('PGPASSWORD', '')),
        'HOST': os.environ.get('DB_HOST', 'localhost'),
        'PORT': os.environ.get('DB_PORT', '5432'),
        'CONN_MAX_AGE': 60,
    }
}

# Bộ nhớ đệm trong tiến trình: dùng cho hình học ô lưới và các thống kê ít thay đổi
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}

# Quy tắc mật khẩu: không giống tên, đủ dài, không quá phổ biến, không toàn số
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Ngôn ngữ tiếng Việt, múi giờ Việt Nam
LANGUAGE_CODE = 'vi'
TIME_ZONE = 'Asia/Ho_Chi_Minh'
USE_I18N = True
USE_TZ = True

# File tĩnh (CSS, JS, ảnh) phục vụ ở đường dẫn /static/
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
