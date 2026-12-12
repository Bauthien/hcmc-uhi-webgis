# FILE: quantri/caidat.py - trang CÀI ĐẶT /manage/settings/ (giao diện: quantri/templates/quantri/settings.html)
# caidat.py - trang "Cài đặt" của Quản trị viên:
#   * Hồ sơ của tôi: đổi họ tên, email, ảnh đại diện, mật khẩu.
#   * Giao diện trang web: đổi tên web, dòng mô tả, logo (hiện ở WebGIS, trang quản trị, đăng nhập, 404).
# Ảnh tải lên được kiểm tra bằng Pillow (đúng là ảnh, tối đa 4 MB), thu nhỏ rồi lưu thẳng vào CSDL
# (không cần thư mục media), phục vụ qua /branding/logo.png và /manage/avatar/<id>.png.
import io

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_not_required, login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.views.decorators.cache import cache_control

from .models import Profile, SiteSetting
from .roles import admin_required, vi_errors

MAX_IMAGE_MB = 4


class ImageError(Exception):
    pass


def _process_image(f, size, square):
    """Đọc ảnh tải lên -> PNG thu nhỏ. square=True: cắt giữa thành hình vuông (ảnh đại diện)."""
    from PIL import Image, UnidentifiedImageError
    if f.size > MAX_IMAGE_MB * 1024 * 1024:
        raise ImageError(f'Ảnh lớn hơn {MAX_IMAGE_MB} MB')
    try:
        im = Image.open(f)
        im.load()
    except (UnidentifiedImageError, OSError):
        raise ImageError('File không phải ảnh hợp lệ (dùng PNG, JPG hoặc WEBP)')
    im = im.convert('RGBA')
    if square:
        s = min(im.size)
        left, top = (im.width - s) // 2, (im.height - s) // 2
        im = im.crop((left, top, left + s, top + s)).resize((size, size), Image.LANCZOS)
    else:
        im.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, 'PNG', optimize=True)
    return buf.getvalue()


@admin_required
def settings_page(request):
    site = SiteSetting.load()
    profile, _ = Profile.objects.get_or_create(user=request.user)
    pw_form = PasswordChangeForm(request.user)
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            # Lưu hồ sơ: họ tên, email, ảnh đại diện
            if action == 'profile':
                u = request.user
                u.first_name = request.POST.get('full_name', '').strip()[:150]
                u.email = request.POST.get('email', '').strip()[:254]
                u.save(update_fields=['first_name', 'email'])
                if request.FILES.get('avatar'):
                    profile.avatar = _process_image(request.FILES['avatar'], 256, square=True)
                if request.POST.get('remove_avatar') == '1':
                    profile.avatar = None
                profile.save()
                messages.success(request, 'Đã lưu hồ sơ của bạn')
            # Đổi mật khẩu
            elif action == 'password':
                pw_form = PasswordChangeForm(request.user, request.POST)
                if pw_form.is_valid():
                    update_session_auth_hash(request, pw_form.save())      # đổi mật khẩu mà không bị đăng xuất
                    messages.success(request, 'Đã đổi mật khẩu')
                    return redirect('quantri:settings')
                messages.error(request, ' '.join(vi_errors(e for errs in pw_form.errors.values() for e in errs)))
                return render(request, 'quantri/settings.html', {'profile': profile, 'pw_form': pw_form,
                                                                 'nav': 'settings'})
            # [SUA-GIAO-DIEN] Đổi tên web, dòng mô tả, logo (hiện trên WebGIS, trang quản trị, đăng nhập)
            elif action == 'site':
                name = request.POST.get('site_name', '').strip()
                if not name:
                    raise ImageError('Tên trang web không được để trống')
                site.site_name = name[:60]
                site.tagline = request.POST.get('tagline', '').strip()[:90]
                if request.FILES.get('logo'):
                    site.logo = _process_image(request.FILES['logo'], 320, square=False)
                if request.POST.get('reset_logo') == '1':
                    site.logo = None
                site.updated_by = request.user
                site.save()
                messages.success(request, 'Đã lưu giao diện trang web (WebGIS, trang quản trị, đăng nhập dùng tên/logo mới)')
            return redirect('quantri:settings')
        except ImageError as e:
            messages.error(request, str(e))
    return render(request, 'quantri/settings.html', {'profile': profile, 'pw_form': pw_form, 'nav': 'settings'})


@login_not_required
@cache_control(public=True, max_age=3600)
def site_logo(request):
    """Logo hiện hành: ảnh admin tải lên, chưa có thì logo mặc định."""
    site = SiteSetting.load()
    if site.logo:
        return HttpResponse(bytes(site.logo), content_type='image/png')
    return redirect(static('branding/logo-mark.png'))


@login_required
@cache_control(private=True, max_age=3600)
def avatar(request, user_id):
    p = Profile.objects.filter(user_id=user_id).only('avatar').first()
    if not p or not p.avatar:
        raise Http404
    return HttpResponse(bytes(p.avatar), content_type='image/png')
