# ==========================================================================================
# FILE: dashboard/views.py   -   CÁC TRANG HTML của app WebGIS
#   index     : trang chủ "/" -> trả về templates/dashboard/index.html
#   not_found : trang lỗi 404 riêng (templates/404.html)
# ==========================================================================================
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect, render
from django.urls import Resolver404, resolve

from quantri.roles import is_admin, role_of


# Trang chủ '/': is_admin quyết định có hiện nút 'Quản trị'; role = tên vai trò hiện cạnh tên người dùng
def index(request):
    # Nút "Quản trị" chỉ hiện với Quản trị viên; quyền thật được kiểm tra lại ở /manage/ (phía máy chủ)
    return render(request, 'dashboard/index.html', {
        'is_admin': is_admin(request.user),
        'role': role_of(request.user) if request.user.is_authenticated else None})


# @login_not_required: trang 404 xem được cả khi chưa đăng nhập
@login_not_required
def not_found(request, exception=None):
    """Trang 404 riêng (trái đất chibi cầm bảng SORRY), mã trạng thái vẫn là 404.
    Gõ thiếu dấu "/" cuối (vd /manage) thì chuyển sang đường dẫn đúng như APPEND_SLASH của Django."""
    path = request.path_info
    # Gõ thiếu '/' ở cuối -> thử thêm '/' xem có trang thật không, có thì chuyển hướng sang
    if not path.endswith('/'):
        try:
            match = resolve(path + '/')
            if match.func is not not_found:
                qs = request.META.get('QUERY_STRING', '')
                return redirect(request.path + '/' + (f'?{qs}' if qs else ''), permanent=False)
        except Resolver404:
            pass
    return render(request, '404.html', status=404)
