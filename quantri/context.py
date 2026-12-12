# FILE: quantri/context.py - biến dùng chung cho MỌI template (khai báo trong settings.py TEMPLATES > context_processors)
#  brand = tên web/logo; is_admin_user, user_role = vai trò; my_avatar = ảnh đại diện
# context.py - đưa thông tin vai trò vào mọi template (để ẩn/hiện menu quản trị).
# Chỉ là hiển thị; quyền thật vẫn kiểm tra ở view bằng @admin_required.
from django.urls import reverse

from .roles import is_admin, role_of


def roles(request):
    u = getattr(request, 'user', None)
    ctx = {'is_admin_user': is_admin(u),
           'user_role': role_of(u) if u is not None and u.is_authenticated else None}
    # Tên web, dòng mô tả, logo, ảnh đại diện (đổi được ở Quản trị > Cài đặt)
    from .models import Profile, SiteSetting
    try:
        s = SiteSetting.load()
        ctx['brand'] = {'name': s.site_name, 'tagline': s.tagline, 'custom_logo': bool(s.logo),
                       'logo_url': f"{reverse('site_logo')}?v={int(s.updated_at.timestamp())}"}
        if u is not None and u.is_authenticated:
            p = Profile.objects.filter(user=u).only('avatar', 'updated_at').first()
            if p and p.avatar:
                ctx['my_avatar'] = f"{reverse('quantri:avatar', args=[u.pk])}?v={int(p.updated_at.timestamp())}"
    except Exception:          # chưa migrate: dùng mặc định
        ctx['brand'] = {'name': 'WebGIS TP.HCM', 'tagline': 'Môi trường đô thị · lưới 1 km', 'custom_logo': False,
                       'logo_url': reverse('site_logo')}
    return ctx
