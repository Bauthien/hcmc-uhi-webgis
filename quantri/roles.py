# ==========================================================================================
# FILE: quantri/roles.py   -   PHÂN QUYỀN (2 vai trò: Quản trị viên, Người xem)
# [SUA-QUYEN] Đổi tên vai trò: sửa GROUP_ADMIN / GROUP_VIEWER. Kiểm tra quyền admin: is_admin(); chặn trang: @admin_required
# ==========================================================================================
# roles.py - phân quyền. Dùng hệ thống xác thực có sẵn của Django (mật khẩu băm PBKDF2, phiên đăng nhập,
# CSRF, nhóm quyền) - không tự viết lại phần xác thực. Chỉ định nghĩa 2 nhóm:
#   Quản trị viên : vào /manage/ - cập nhật dữ liệu, tải CSV, chạy dự báo, bật/tắt chỉ số, quản lý tài khoản
#   Người xem     : chỉ xem WebGIS (bản đồ, biểu đồ, dự báo, kiểm định, xuất CSV)
# Mọi trang/thao tác quản trị đều kiểm tra quyền ở PHÍA MÁY CHỦ bằng @admin_required (ẩn nút trên giao diện
# là chưa đủ, vì người dùng có thể gửi yêu cầu trực tiếp).
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

GROUP_ADMIN = 'Quản trị viên'
GROUP_VIEWER = 'Người xem'
ROLES = [(GROUP_ADMIN, 'Quản trị viên'), (GROUP_VIEWER, 'Người xem')]


# is_admin(): là superuser hoặc thuộc nhóm 'Quản trị viên'
def is_admin(user):
    return bool(user and user.is_authenticated and user.is_active and
                (user.is_superuser or user.groups.filter(name=GROUP_ADMIN).exists()))


# role_of(): tên vai trò để hiển thị
def role_of(user):
    return GROUP_ADMIN if is_admin(user) else GROUP_VIEWER


def admin_required(view):
    """Chưa đăng nhập -> chuyển tới trang đăng nhập; đăng nhập nhưng không phải quản trị -> lỗi 403."""
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not is_admin(request.user):
            raise PermissionDenied('Chỉ quản trị viên được vào trang này')
        return view(request, *args, **kwargs)
    return wrapper


# set_role(): gỡ khỏi cả 2 nhóm rồi thêm vào nhóm mới
def set_role(user, role):
    from django.contrib.auth.models import Group
    admin_g, _ = Group.objects.get_or_create(name=GROUP_ADMIN)
    viewer_g, _ = Group.objects.get_or_create(name=GROUP_VIEWER)
    user.groups.remove(admin_g, viewer_g)
    user.groups.add(admin_g if role == GROUP_ADMIN else viewer_g)


# Một vài câu báo lỗi mật khẩu của Django chưa có bản tiếng Việt -> dịch tại đây (dùng ở đăng ký, tài khoản, cài đặt)
_PW_VI = [
    (r'This password is too short\. It must contain at least (\d+) characters?\.', r'Mật khẩu quá ngắn, cần ít nhất \1 ký tự.'),
    (r'This password is too similar to the (.+)\.', r'Mật khẩu quá giống thông tin tài khoản.'),
    (r'This password is too common\.', 'Mật khẩu này quá phổ biến.'),
    (r'This password is entirely numeric\.', 'Mật khẩu này hoàn toàn là số.'),
]


# vi_errors(): dịch các câu lỗi mật khẩu tiếng Anh sang tiếng Việt
def vi_errors(messages):
    import re
    out = []
    for m in messages:
        for pat, rep in _PW_VI:
            m = re.sub(pat, rep, m)
        out.append(m)
    return out
