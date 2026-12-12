# FILE: quantri/accounts.py - trang ĐĂNG KÝ /dang-ky/ (giao diện: quantri/templates/registration/signup.html)
# accounts.py - đăng ký tài khoản Người xem (tự phục vụ).
# Người xem KHÔNG cần tài khoản để xem WebGIS; tài khoản chỉ cần khi xuất báo cáo CSV.
# Tài khoản tự đăng ký luôn là "Người xem"; chỉ Quản trị viên mới nâng quyền được (trang /manage/users/).
import re

from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from .roles import GROUP_VIEWER, set_role, vi_errors


def _safe_next(request, url):
    """Chỉ chuyển về địa chỉ trong cùng trang web (chống open redirect)."""
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return url
    return '/'


@login_not_required
def signup(request):
    nxt = request.POST.get('next') or request.GET.get('next') or ''
    if request.user.is_authenticated:
        return redirect(_safe_next(request, nxt))
    form = {}
    if request.method == 'POST':
        User = get_user_model()
        form = request.POST
        username = form.get('username', '').strip()
        email = form.get('email', '').strip()
        p1, p2 = form.get('password1', ''), form.get('password2', '')
        # Lỗi gom theo từng ô để hiện ngay dưới ô đó (không hiện chung một chỗ)
        errors = {}
        # Kiểm tra từng ô; lỗi gom theo tên ô để hiện ngay dưới ô đó
        if not re.fullmatch(r'[\w.@+-]{3,150}', username):
            errors['username'] = ['Tên đăng nhập 3-150 ký tự, chỉ gồm chữ, số và . @ + - _']
        elif User.objects.filter(username__iexact=username).exists():
            errors['username'] = ['Tên đăng nhập đã có người dùng']
        if email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            errors['email'] = ['Email không hợp lệ']
        if p1 != p2:
            errors['password2'] = ['Hai lần nhập mật khẩu không khớp']
        else:
            try:
                validate_password(p1, User(username=username, email=email))
            except ValidationError as e:
                errors['password1'] = vi_errors(e.messages)
        if not errors:
            # Hợp lệ: tạo tài khoản, gán vai trò Người xem, đăng nhập luôn rồi chuyển về trang trước
            u = User.objects.create_user(username=username, password=p1, email=email,
                                         first_name=form.get('full_name', '').strip()[:150])
            set_role(u, GROUP_VIEWER)
            login(request, u)
            messages.success(request, f'Chào {u.get_full_name() or u.username}! Tài khoản Người xem đã sẵn sàng, '
                                      'bạn có thể xuất báo cáo CSV.')
            return redirect(_safe_next(request, nxt))
        return render(request, 'registration/signup.html', {'form': form, 'next': nxt, 'errors': errors})
    return render(request, 'registration/signup.html', {'form': form, 'next': nxt, 'errors': {}})
