# ==========================================================================================
# FILE: check_api.py   -   TỰ KIỂM TRA toàn bộ API + phân quyền trên CSDL thật
# Chạy: python manage.py check_api   (in ✓/✗ cho từng hạng mục)
# Lưu ý [SUA-CHI-SO]: nhiều phép kiểm tra dùng indicator=LST. Nếu gỡ LST thì các dòng đó sẽ báo ✗ (đổi LST thành chỉ số khác).
# ==========================================================================================
# check_api.py - gọi tất cả API và trang quản trị trên database thật, kiểm tra kết quả và phân quyền.
# Cách dùng: python manage.py check_api
# (Không dùng "manage.py test" vì trình chạy test tạo database rỗng, còn các bảng ở đây là managed=False.)
# Số tháng không cố định nữa (dữ liệu được cập nhật hằng tháng) nên các kiểm tra đọc theo /api/meta/.
import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.test import Client

from quantri.roles import GROUP_ADMIN, GROUP_VIEWER, set_role


class Command(BaseCommand):
    help = 'Gọi tất cả endpoint của WebGIS trên database thật và báo lỗi nếu có'

    def handle(self, *args, **opts):
        self.failures = 0
        User = get_user_model()
        temp = []
        try:
            for name, role in (('_check_viewer', GROUP_VIEWER), ('_check_admin', GROUP_ADMIN)):
                u, _ = User.objects.get_or_create(username=name)
                u.set_unusable_password(); u.is_active = True; u.save()
                set_role(u, role); temp.append(u)
            self.check_roles(*temp)
            c = Client(HTTP_HOST='localhost')
            c.force_login(temp[0])                    # API chạy với quyền Người xem
            self.check_api(c)
        finally:
            for u in temp:
                u.delete()
        if self.failures:
            self.stdout.write(self.style.ERROR(f'\n{self.failures} kiểm tra KHÔNG đạt'))
        else:
            self.stdout.write(self.style.SUCCESS('\nTất cả kiểm tra đều đạt'))

    # check_roles(): kiểm tra quyền (khách, Người xem, Quản trị viên) với từng trang/API
    def check_roles(self, viewer, admin):
        anon = Client(HTTP_HOST='localhost')
        r = anon.get('/manage/')
        self.report(r.status_code == 302 and '/dang-nhap/' in r['Location'], 'chưa đăng nhập: /manage/ chuyển tới đăng nhập')
        if settings.WEBGIS_REQUIRE_LOGIN:
            r = anon.get('/api/meta/')
            self.report(r.status_code == 302, 'chưa đăng nhập: API bị chặn (WEBGIS_REQUIRE_LOGIN=1)')
        self.report(anon.get('/dang-nhap/').status_code == 200, 'trang đăng nhập mở được')
        self.report(anon.get('/dang-ky/').status_code == 200, 'trang đăng ký mở được')
        if not settings.WEBGIS_REQUIRE_LOGIN:
            page = anon.get('/')
            self.report(page.status_code == 200 and b'/dang-ky/' in page.content, 'khách: xem WebGIS không cần đăng nhập, có nút Đăng ký')
            self.report(anon.get('/api/meta/').status_code == 200, 'khách: API xem dữ liệu mở')
        r = anon.get('/api/export/?mode=history&indicator=LST&month=2020-01')
        self.report(r.status_code == 401, 'khách: xuất CSV bị chặn ở máy chủ (401)')
        cv = Client(HTTP_HOST='localhost'); cv.force_login(viewer)
        for url in ['/manage/', '/manage/upload/', '/manage/users/', '/manage/indicators/']:
            self.report(cv.get(url).status_code == 403, f'Người xem: {url} -> 403')
        r = cv.post('/manage/run/forecast/')
        self.report(r.status_code == 403, 'Người xem: gửi thẳng POST /manage/run/forecast/ -> 403')
        page = cv.get('/')
        self.report(page.status_code == 200 and b'/manage/' not in page.content, 'Người xem: WebGIS không có nút Quản trị')
        ca = Client(HTTP_HOST='localhost'); ca.force_login(admin)
        for url in ['/manage/', '/manage/upload/', '/manage/users/', '/manage/indicators/']:
            self.report(ca.get(url).status_code == 200, f'Quản trị viên: {url} -> 200')
        self.report(b'/manage/' in ca.get('/').content, 'Quản trị viên: WebGIS có nút Quản trị')
        self.report(ca.get('/manage/forecast/').status_code == 200, 'Quản trị viên: trang Dự báo theo yêu cầu')
        r = cv.get('/api/export/?mode=history&indicator=LST&month=2020-01&district=all')
        body = r.content.decode('utf-8-sig')
        self.report(r.status_code == 200 and r['Content-Type'].startswith('text/csv') and len(body.splitlines()) > 1900,
                    f'Người xem: xuất CSV {r.get("X-Rows")} ô (2020-01, LST)')
        if not getattr(settings, 'ENABLE_DJANGO_ADMIN', False):
            self.report(ca.get('/admin/').status_code == 404, '/admin/ mặc định của Django đã tắt')

    # check_api(): gọi từng API, kiểm tra dữ liệu trả về và các tham số sai bị từ chối
    def check_api(self, c):
        def get(url, status=200):
            r = c.get(url)
            ok = r.status_code == status
            self.report(ok, f'{url} -> {r.status_code}')
            return json.loads(r.content) if r['Content-Type'].startswith('application') else None

        h = get('/api/health/')
        fixed = {'district': 22, 'grid_cell': 1981, 'reliability': 40}
        self.report(all(h['rows'][k] == v for k, v in fixed.items()), f'số dòng các bảng: {h["rows"]}')
        m = get('/api/meta/')
        hm, fm = m['history_months'], [f['month'] for f in m['forecast_months']]
        self.report(hm[0] == '2020-01' and len(hm) >= 72, f'meta: {len(hm)} tháng lịch sử ({hm[0]}..{hm[-1]})')
        # tháng dự báo đầu = tháng sau tháng lịch sử cuối (hoặc chính tháng đó nếu ERA5 chưa phát hành)
        # tháng dự báo cuối = mốc admin chọn ở "Dự báo theo yêu cầu" (ít nhất 4 tháng sau dữ liệu cuối)
        from django.db import connection as _c
        from ingest.forecast_service import stored_end
        _c.ensure_connection()
        end = f'{stored_end(_c.connection):%Y-%m}'
        y, mo = map(int, hm[-1].split('-')); t = y * 12 + mo - 1 + 4
        end = max(end, f'{t // 12}-{t % 12 + 1:02d}')
        self.report(len(fm) >= 4 and fm[0] >= hm[-1] and hm[-1] < fm[1] and fm[-1] == end,
                    f'meta: {len(fm)} tháng dự báo ({fm[0]}..{fm[-1]}, mốc đã chọn {end}), nối tiếp tháng lịch sử cuối {hm[-1]}')
        self.report(len(m['districts']) == 22, 'meta: 22 quận/huyện')
        self.report(len(get('/api/cells/')['features']) == 1981, 'cells: 1.981 ô GeoJSON')
        self.report(len(get('/api/districts/')['features']) == 22, 'districts: 22 đa giác')
        page = c.get('/')
        self.report(page.status_code == 200 and b'id="map"' in page.content, 'trang chủ hiển thị')

        last, did = hm[-1], m['districts'][0]['id']
        for ind in [i['id'] for i in m['indicators']]:
            v = get(f'/api/values/?mode=history&indicator={ind}&month={last}')
            self.report(v['n_cells'] > 1800 or ind in ('T2M', 'PRECIP'), f'values {ind} {last}: {v["n_cells"]} ô')
            f = get(f'/api/forecast/?indicator={ind}&district=all')
            meta_ind = next(i for i in m['indicators'] if i['id'] == ind)
            if not meta_ind['forecast']:
                # admin không chọn dự báo chỉ số này: API trả rỗng, WebGIS đánh dấu "không dự báo"
                self.report(f['forecast'] == [], f'forecast {ind}: không được chọn dự báo (rỗng)')
                fc_months = []
            else:
                self.report(len(f['forecast']) >= 4 and len(f['reliability']) == 4,
                            f'forecast {ind}: {len(f["forecast"])} tháng ({f["forecast"][0]["month"]}..{f["forecast"][-1]["month"]})')
                fc_months = [f['forecast'][0]['month'], f['forecast'][-1]['month']]
            for mo in fc_months:
                for view in ('forecast', 'climatology', 'diff'):
                    v = get(f'/api/values/?mode=forecast&indicator={ind}&month={mo}&view={view}')
                    self.report(v['n_cells'] == 1981, f'values dự báo {ind} {mo} {view}: {v["n_cells"]} ô, '
                                                      f'tầm {v["horizon"]} ({v["method"]})')
            s = get(f'/api/series/?indicator={ind}&district={did}')
            self.report(len(s['city']) == len(hm) and len(s['district']) == len(hm), f'series {ind}')
            val = get(f'/api/validation/?indicator={ind}&district=all')
            if val['months']:
                self.report(val['metrics']['n'] > 0, f'validation {ind}: {len(val["months"])} tháng, RMSE '
                            f'{val["metrics"]["rmse_model"]:.5f}, so khí hậu {val["metrics"]["vs_climatology_pct"]:+.1f}%')
            else:
                self.report(val['metrics'].get('n') == 0, f'validation {ind}: chưa có tháng 2026 nào (trạng thái rỗng)')
            r = get(f'/api/ranking/?mode=history&indicator={ind}&month={last}&observed_only=1')
            self.report(len(r['districts']) == 22, f'ranking {ind}')

        bad = get('/api/values/?mode=history&indicator=LST&month=2020-05&observed_only=1')
        self.report(bad['n_cells'] == 0 and bad['landsat_missing'], 'tháng thiếu Landsat: không có ô quan sát')
        loc = get('/api/locate/?lon=106.70&lat=10.78')
        self.report(loc['found'], f'locate (106.70, 10.78): {loc.get("district")}')
        for url in ['/api/values/?mode=history&indicator=XYZ&month=2026-08',
                    '/api/values/?mode=history&indicator=LST&month=2030-01',
                    '/api/values/?mode=history&indicator=LST&month=abc',
                    "/api/values/?mode=history&indicator=LST;DROP TABLE x&month=2026-08",
                    '/api/series/?indicator=LST&district=999',
                    f'/api/values/?mode=forecast&indicator={next(i["id"] for i in m["indicators"] if i["forecast"])}&month={fm[-1]}&view=x',
                    '/api/locate/?lon=a&lat=b']:
            get(url, status=400)

    # report(): in ✓ hoặc ✗ và đếm số lỗi
    def report(self, ok, msg):
        if not ok:
            self.failures += 1
        self.stdout.write((self.style.SUCCESS('  ĐẠT ') if ok else self.style.ERROR('  LỖI ')) + msg)
