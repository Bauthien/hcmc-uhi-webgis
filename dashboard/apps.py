# FILE: dashboard/apps.py - khai báo app 'dashboard' (WebGIS) với Django. Không cần sửa.
from django.apps import AppConfig


class DashboardConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'dashboard'
