# ==========================================================================================
# FILE: quantri/models.py   -   CÁC BẢNG DO DJANGO TẠO (python manage.py migrate)
#   Job              : mỗi lần bấm nút cập nhật = 1 dòng (trạng thái, nội dung in ra)
#   IndicatorSetting : [SUA-CHI-SO] bật/tắt chỉ số trên WebGIS (bảng quantri_indicatorsetting)
#   SiteSetting      : tên web, dòng mô tả, logo
#   Profile          : ảnh đại diện người dùng
# Sửa model xong phải chạy: python manage.py makemigrations quantri && python manage.py migrate
# ==========================================================================================
# models.py - 2 bảng do Django quản lý (tạo bằng "python manage.py migrate").
from django.conf import settings
from django.db import models


class Job(models.Model):
    """Một lần bấm nút trên trang quản trị = một tác vụ chạy nền gọi lệnh update_data."""
    # [SUA] Danh sách loại tác vụ (mã, chữ hiển thị). Thêm nút mới thì thêm ở đây và trong jobs.command_calls
    KINDS = [('fetch', 'Tự lấy dữ liệu từ vệ tinh (GEE)'), ('next', 'Cập nhật tháng kế tiếp (file có sẵn)'), ('all', 'Cập nhật mọi tháng còn thiếu'),
             ('upload', 'Nạp file CSV tải lên'), ('era5', 'Cập nhật ERA5 cho tháng đã nạp'),
             ('forecast', 'Chạy lại dự báo'), ('train', 'Huấn luyện lại mô hình'),
             ('reset', 'Đưa dữ liệu về hết 12/2025 (demo)')]
    STATUS = [('queued', 'Đang chờ'), ('running', 'Đang chạy'), ('ok', 'Hoàn tất'), ('error', 'Lỗi'),
              ('stopped', 'Đã dừng')]

    kind = models.CharField(max_length=20, choices=KINDS)
    params = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='queued')
    message = models.TextField(blank=True)          # dòng tóm tắt cuối cùng (hoặc thông báo lỗi)
    output = models.TextField(blank=True)           # toàn bộ nội dung lệnh in ra, để xem tiến trình
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    cancel_requested = models.BooleanField(default=False)   # admin bấm "Dừng": dừng trước tháng kế tiếp

    class Meta:
        ordering = ['-id']
        verbose_name = 'tác vụ cập nhật'

    def __str__(self):
        return f'#{self.id} {self.get_kind_display()} ({self.get_status_display()})'

    @property
    def running(self):
        return self.status in ('queued', 'running')


class IndicatorSetting(models.Model):
    """Bật/tắt từng chỉ số trên WebGIS. Chỉ số không có dòng ở đây = đang bật."""
    indicator = models.CharField(max_length=20, unique=True)
    enabled = models.BooleanField(default=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'cấu hình chỉ số'

    def __str__(self):
        return f'{self.indicator}: {"bật" if self.enabled else "tắt"}'


class SiteSetting(models.Model):
    """Cài đặt giao diện web do Quản trị viên đổi được (chỉ có 1 dòng, pk=1): tên web, dòng mô tả, logo."""
    site_name = models.CharField(max_length=60, default='WebGIS TP.HCM')
    tagline = models.CharField(max_length=90, default='Môi trường đô thị · lưới 1 km')
    logo = models.BinaryField(null=True, blank=True)        # ảnh PNG đã thu nhỏ; trống = dùng logo mặc định
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        verbose_name = 'cài đặt giao diện'

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Profile(models.Model):
    """Hồ sơ người dùng: ảnh đại diện (PNG đã cắt vuông, thu nhỏ)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    avatar = models.BinaryField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'hồ sơ người dùng'
