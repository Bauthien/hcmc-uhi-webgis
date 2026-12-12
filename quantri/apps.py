# FILE: quantri/apps.py - khai báo app 'quantri' (trang quản trị) với Django. Không cần sửa.
from django.apps import AppConfig


class QuantriConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'quantri'
    verbose_name = 'Quản trị WebGIS'
