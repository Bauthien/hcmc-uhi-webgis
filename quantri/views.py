# ==========================================================================================
# FILE: quantri/views.py   -   CÁC TRANG QUẢN TRỊ /manage/ (chỉ Quản trị viên)
# MỤC LỤC (mỗi hàm = 1 trang hoặc 1 nút; địa chỉ xem quantri/urls.py, giao diện ở quantri/templates/quantri/):
#   dashboard ..... /manage/                  Tổng quan + các nút cập nhật      -> dashboard.html
#   run ........... /manage/run/<loại>/       Bấm nút cập nhật/dự báo/huấn luyện -> chạy nền qua jobs.py
#   gee_status .... kiểm tra kết nối Google Earth Engine
#   job_cancel, job_status ... dừng / xem tiến trình tác vụ
#   forecast ...... /manage/forecast/         Dự báo theo yêu cầu               -> forecast.html
#   upload ........ /manage/upload/           Nhập dữ liệu CSV                  -> upload.html
#   indicators .... /manage/indicators/       [SUA-CHI-SO] Gắn/gỡ chỉ số        -> indicators.html
#   users, user_action ... /manage/users/     Quản lý tài khoản                 -> users.html
# ==========================================================================================
# views.py - các trang quản trị /manage/. Mọi view đều có @admin_required (kiểm tra quyền phía máy chủ),
# mọi thao tác thay đổi dữ liệu chỉ nhận POST và được Django kiểm tra mã CSRF.
import re
import time
from datetime import date

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

# INDICATORS: danh sách chỉ số dùng chung với WebGIS (dashboard/api.py); bump_data_version: báo web lấy dữ liệu mới
from dashboard.api import INDICATORS, bump_data_version
# Các module xử lý dữ liệu ở thư mục ingest/ (cấu hình, dự báo, lấy dữ liệu vệ tinh, nạp tháng)
from ingest import config as C
from ingest.forecast_service import models_ready
from ingest import gee_fetch as gee
from ingest.load_month import add_months

from .jobs import BusyError, current_job, run_dry, start_job
from .models import IndicatorSetting, Job
from .roles import GROUP_ADMIN, ROLES, admin_required, role_of, set_role, vi_errors

# Mô hình người dùng của Django; giới hạn dung lượng file CSV tải lên (30 MB)
User = get_user_model()
MAX_UPLOAD_MB = 30


# _rows(): chạy SQL trả danh sách dict (giống rows() ở api.py)
def _rows(sql, params=()):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


# _table_exists(): bảng có tồn tại trong CSDL không
def _table_exists(name):
    with connection.cursor() as cur:
        cur.execute('SELECT to_regclass(%s) IS NOT NULL', [name])
        return cur.fetchone()[0]


def _status():
    """Số liệu cho trang tổng quan, đọc trực tiếp từ CSDL."""
    s = _rows('SELECT min(obs_month) AS first, max(obs_month) AS last, count(DISTINCT obs_month) AS n_months, '
              'count(*) AS n_rows FROM observation')[0]
    s['next'] = add_months(s['last'], 1) if s['last'] else None
    s['next_file'] = bool(s['next'] and C.grid_path(s['next']).exists())
    # Các file có sẵn LIÊN TIẾP từ tháng kế tiếp -> nạp được đến tháng nào (cho ô "Nạp đến tháng")
    s['file_until'] = None
    m = s['next']
    while m and C.grid_path(m).exists():
        s['file_until'], m = m, add_months(m, 1)
    if s['next']:
        s['next_ready'], s['next_ready_from'] = gee.month_ready(s['next'])
    s['gee_project'] = gee.PROJECT_ID
    s['models_ready'] = models_ready()
    fc = _rows('SELECT min(target_month) AS a, max(target_month) AS b, count(*) AS n FROM forecast')[0]
    s['forecast'] = fc
    has_info = _table_exists('month_info')
    s['months'] = _rows('SELECT * FROM month_info ORDER BY obs_month DESC') if has_info else []
    s['no_era5'] = [m for m in s['months'] if not m['era5_available']]
    s['logs'] = _rows('SELECT * FROM ingest_log ORDER BY log_id DESC LIMIT 25') if _table_exists('ingest_log') else []
    v = _rows('SELECT min(obs_month) AS a, max(obs_month) AS b, count(DISTINCT obs_month) AS n FROM validation_2026')
    s['validation'] = v[0]
    # Mốc "dự báo đến tháng" admin đã chọn (được ghi nhớ, kể cả sau khi đưa dữ liệu về 12/2025)
    saved = _rows("SELECT value->>'forecast_end' AS e FROM app_meta WHERE key = 'meta'")
    s['forecast_end_saved'] = (saved[0]['e'] if saved else None) or f'{C.FORECAST_END:%Y-%m}'
    s['train_end'] = C.TRAIN_END
    s['n_2026'] = len(s['months'])
    # Dòng thời gian 4 giai đoạn (giống WebGIS): tỉ lệ độ rộng cố định, chữ ghi số tháng thật
    if fc['n']:
        n_xgb = _rows("SELECT count(DISTINCT target_month) AS n FROM forecast WHERE method = 'xgb'")[0]['n']
        s['fc_xgb_end'] = add_months(fc['a'], max(n_xgb, 1) - 1)
        s['fc_clim_start'] = add_months(fc['a'], n_xgb)
    return s


# Trang Tổng quan /manage/: st = số liệu trạng thái, job = tác vụ đang chạy, jobs = 30 tác vụ gần nhất
@admin_required
def dashboard(request):
    return render(request, 'quantri/dashboard.html', {
        'st': _status(), 'job': current_job(), 'jobs': Job.objects.select_related('created_by')[:30],
        'train_end': C.TRAIN_END, 'forecast_end': C.FORECAST_END, 'nav': 'dashboard'})


# Tháng kế tiếp cần nạp = tháng mới nhất trong CSDL + 1
def _status_next():
    with connection.cursor() as cur:
        cur.execute('SELECT max(obs_month) FROM observation')
        last = cur.fetchone()[0]
    return add_months(last, 1) if last else None


# @require_POST: chỉ nhận POST (bấm nút trong form), Django tự kiểm tra mã CSRF
@admin_required
@require_POST
def run(request, kind):
    """Các nút bấm: next, all, forecast, train, era5, reset."""
    params = {}
    # Chỉ chấp nhận các loại tác vụ có trong danh sách này
    if kind not in ('fetch', 'next', 'all', 'forecast', 'train', 'era5', 'reset'):
        messages.error(request, 'Thao tác không hợp lệ')
        return redirect('quantri:dashboard')
    if kind == 'era5':
        params['month'] = request.POST.get('month', '')
        if not re.fullmatch(r'\d{4}-\d{2}', params['month']):
            messages.error(request, 'Tháng không hợp lệ')
            return redirect('quantri:dashboard')
    if kind in ('all', 'fetch') and request.POST.get('to'):
        # "Nạp đến tháng ...": nạp lần lượt từ tháng kế tiếp đến tháng chọn, 1 lần bấm
        to, nxt = _ym(request.POST['to']), _status_next()
        if not to:
            messages.error(request, 'Tháng "nạp đến" không hợp lệ')
            return redirect('quantri:dashboard')
        if nxt and to < nxt:
            messages.error(request, f'Dữ liệu đã có đến {add_months(nxt, -1):%m/%Y}; hãy chọn từ {nxt:%m/%Y} trở đi '
                                    '(muốn quay lại thì dùng "Đưa dữ liệu về 12/2025").')
            return redirect('quantri:dashboard')
        params['to'] = f'{to:%Y-%m}'
    # Nút xóa dữ liệu (demo) phải gõ đúng chữ XOA để xác nhận
    if kind == 'reset' and request.POST.get('confirm', '').strip().upper() != 'XOA':
        messages.error(request, 'Gõ đúng chữ XOA để xác nhận xóa dữ liệu 2026')
        return redirect('quantri:dashboard')
    # Tạo tác vụ chạy nền (jobs.start_job); đang có tác vụ khác thì báo lỗi BusyError
    try:
        job = start_job(kind, params, request.user)
        to = f' đến {params["to"][5:]}/{params["to"][:4]}' if params.get('to') else ''
        messages.success(request, f'Đã bắt đầu: {job.get_kind_display()}{to} (tác vụ #{job.id})')
    except BusyError as e:
        messages.error(request, str(e))
    return redirect('quantri:dashboard')


@admin_required
def gee_status(request):
    """Kiểm tra kết nối Google Earth Engine (gọi bằng JS sau khi trang tải, vì mất vài giây)."""
    ok, msg = gee.status()
    return JsonResponse({'ok': ok, 'message': msg})


@admin_required
@require_POST
def job_cancel(request, pk):
    """Nút Dừng: không cắt ngang tháng đang xử lý (tránh dữ liệu dở dang), mà dừng TRƯỚC tháng kế tiếp."""
    j = get_object_or_404(Job, pk=pk)
    if j.running:
        j.cancel_requested = True
        j.save(update_fields=['cancel_requested'])
    return JsonResponse({'ok': True, 'message': 'Sẽ dừng sau khi xong tháng đang xử lý'})


# Trang quản trị hỏi địa chỉ này mỗi 2 giây để hiện tiến trình (output = nội dung lệnh in ra)
@admin_required
def job_status(request, pk):
    j = get_object_or_404(Job, pk=pk)
    return JsonResponse({'id': j.id, 'status': j.status, 'status_text': j.get_status_display(),
                         'message': j.message, 'output': j.output[-6000:], 'running': j.running,
                         'cancel_requested': j.cancel_requested, 'kind': j.kind})


# ---------------- Dự báo theo yêu cầu ----------------
# _ym('2026-05') -> date(2026, 5, 1); sai dạng -> None
def _ym(s):
    m = re.fullmatch(r'(\d{4})-(\d{2})', s or '')
    return date(int(m.group(1)), int(m.group(2)), 1) if m and 1 <= int(m.group(2)) <= 12 else None


@admin_required
def forecast(request):
    """Admin chọn: dự báo đến tháng nào, cho chỉ số nào -> chạy nền. Mốc được ghi nhớ cho lần cập nhật sau."""
    from ingest.forecast_service import MAX_AHEAD
    with connection.cursor() as cur:
        cur.execute('SELECT max(obs_month) FROM observation')
        last = cur.fetchone()[0]
        cur.execute("SELECT value->>'forecast_end' FROM app_meta WHERE key = 'meta'")
        saved = (cur.fetchone() or [None])[0]
    # Khoảng tháng được chọn: ít nhất 4 tháng tới, nhiều nhất MAX_AHEAD tháng tới
    min_end, max_end = add_months(last, 4), add_months(last, MAX_AHEAD)
    if request.method == 'POST':
        end = _ym(request.POST.get('until'))
        # [SUA-CHI-SO] Chỉ nhận chỉ số nằm trong ingest/config.py FORECAST_TARGETS
        targets = [t for t in request.POST.getlist('targets') if t in C.FORECAST_TARGETS]
        if not end or not (min_end <= end <= max_end):
            messages.error(request, f'Tháng dự báo cuối phải từ {min_end:%m/%Y} đến {max_end:%m/%Y}')
        elif not targets:
            messages.error(request, 'Chọn ít nhất 1 chỉ số')
        else:
            # luôn gửi rõ danh sách (kể cả đủ 10) để hệ thống ghi nhớ đúng lựa chọn mới
            params = {'until': f'{end:%Y-%m}', 'targets': ','.join(targets)}
            try:
                job = start_job('forecast', params, request.user)
                messages.success(request, f'Đang dự báo đến {end:%m/%Y} cho {len(targets)} chỉ số (tác vụ #{job.id})')
                return redirect('quantri:dashboard')
            except BusyError as e:
                messages.error(request, str(e))
    # Bảng tóm tắt dự báo hiện có của từng chỉ số
    summary = _rows("""SELECT indicator, min(target_month) AS a, max(target_month) AS b, min(issued_month) AS issued,
                              count(DISTINCT target_month) FILTER (WHERE method = 'xgb') AS n_xgb,
                              count(DISTINCT target_month) FILTER (WHERE method = 'climatology') AS n_clim
                       FROM forecast GROUP BY indicator ORDER BY indicator""")
    names = {k: v['name'] for k, v in INDICATORS.items()}
    for s in summary:
        s['name'] = names.get(s['indicator'], s['indicator'])
    return render(request, 'quantri/forecast.html', {
        'nav': 'forecast', 'job': current_job(), 'last': last, 'summary': summary,
        'targets': [(t, names.get(t, t)) for t in C.FORECAST_TARGETS],
        'until': saved or f'{C.FORECAST_END:%Y-%m}', 'min_end': f'{min_end:%Y-%m}', 'max_end': f'{max_end:%Y-%m}',
        'first': add_months(last, 1), 'min_end_d': min_end, 'max_end_d': max_end,
        'cur_end': _rows('SELECT max(target_month) AS b FROM forecast')[0]['b'],
        'chosen': [r['indicator'] for r in _rows('SELECT DISTINCT indicator FROM forecast')] or C.FORECAST_TARGETS,
        'horizons': C.HORIZONS})


# ---------------- Tải CSV lên ----------------
# _save_upload(): kiểm tra đuôi .csv và dung lượng, lưu file vào data/uploads/ với tên do máy chủ đặt
def _save_upload(f, month, prefix):
    if not f.name.lower().endswith('.csv'):
        raise ValidationError('Chỉ nhận file .csv')
    if f.size > MAX_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f'File lớn hơn {MAX_UPLOAD_MB} MB')
    folder = C.BASE_DIR / 'data' / 'uploads'
    folder.mkdir(parents=True, exist_ok=True)
    # Tên file do máy chủ đặt (không dùng tên người dùng gửi) để tránh ghi đè/đường dẫn lạ
    path = folder / f'{prefix}_{month:%Y_%m}_{time.strftime("%Y%m%d_%H%M%S")}.csv'
    with open(path, 'wb') as out:
        for chunk in f.chunks():
            out.write(chunk)
    return str(path)


# Trang Nhập CSV: 'Kiểm tra' (chạy thử, không ghi CSDL) rồi 'Nạp file này' (chạy nền)
@admin_required
def upload(request):
    ctx = {'nav': 'upload', 'job': current_job()}
    with connection.cursor() as cur:
        cur.execute('SELECT max(obs_month) FROM observation')
        last = cur.fetchone()[0]
    ctx['next'] = add_months(last, 1) if last else None
    ctx['last'] = last
    ctx['month_value'] = request.POST.get('month') or (f'{ctx["next"]:%Y-%m}' if ctx['next'] else '')
    ctx['pending'] = request.session.get('pending_upload')
    if request.method == 'POST':
        action = request.POST.get('action')
        # Nút 'Nạp file này' sau khi đã kiểm tra
        if action == 'load_pending':                      # nạp đúng file vừa kiểm tra (không phải chọn lại)
            params = request.session.pop('pending_upload', None)
            if not params or not C.BASE_DIR.joinpath(params['csv']).exists():
                messages.error(request, 'Không còn file đã kiểm tra, hãy tải lên lại')
                return redirect('quantri:upload')
            kind = params.pop('kind', 'upload')
        else:
            # Nút 'Kiểm tra' hoặc 'Nạp thẳng': đọc tháng + file người dùng chọn
            m = request.POST.get('month', '')
            ok = re.fullmatch(r'(\d{4})-(\d{2})', m)
            grid = request.FILES.get('grid')
            try:
                if not ok or not (1 <= int(ok.group(2)) <= 12):
                    raise ValidationError('Tháng phải có dạng YYYY-MM')
                month = date(int(ok.group(1)), int(ok.group(2)), 1)
                if not grid:
                    raise ValidationError('Chưa chọn file GRID (.csv)')
                grid_path = _save_upload(grid, month, 'GRID')
                win = request.FILES.get('win')
                win_path = _save_upload(win, month, 'WIN') if win else None
            except ValidationError as e:
                messages.error(request, ' '.join(vi_errors(e.messages)))
                return render(request, 'quantri/upload.html', ctx)
            params = {'month': m, 'csv': grid_path, 'win': win_path, 'source': request.POST.get('source') or None,
                      'replace': request.POST.get('replace') == '1'}
            kind = 'era5' if request.POST.get('era5_only') == '1' else 'upload'
            # Chỉ kiểm tra (dry-run), lưu lại vào phiên để bấm 'Nạp' không phải chọn file lại
            if action == 'check':
                ok, out = run_dry(m, grid_path, win_path, params['source'], params['replace'], request.user.username)
                if ok and kind == 'upload':
                    request.session['pending_upload'] = {**params, 'kind': kind, 'file_name': grid.name}
                    ctx['pending'] = request.session['pending_upload']
                ctx.update(check_ok=ok, check_out=out, form=request.POST)
                return render(request, 'quantri/upload.html', ctx)
            # "Nạp thẳng": vẫn kiểm tra nhanh (~1 giây) TRƯỚC khi tạo tác vụ -> sai tháng/sai file thì báo lỗi
            # ngay tại trang này, không tạo tác vụ rồi mới hỏng ở nền (trước đây trông như "đã nạp").
            if kind == 'upload':
                ok, out = run_dry(m, grid_path, win_path, params['source'], params['replace'], request.user.username)
                if not ok:
                    ctx.update(check_ok=False, check_out=out, form=request.POST, load_blocked=True)
                    return render(request, 'quantri/upload.html', ctx)
            elif last is None or month > last:
                ctx.update(check_ok=False, form=request.POST, load_blocked=True,
                           check_out=f'"Chỉ cập nhật T2M, lượng mưa" chỉ dùng cho tháng ĐÃ NẠP (đến '
                                     f'{last:%m/%Y}). Tháng {month:%m/%Y} chưa có trong CSDL - hãy nạp đủ tháng trước.')
                return render(request, 'quantri/upload.html', ctx)
        # Tạo tác vụ nạp chạy nền
        request.session.pop('pending_upload', None)
        try:
            job = start_job(kind, params, request.user)
            messages.success(request, f'Đã bắt đầu nạp {params["month"]} (tác vụ #{job.id}). '
                                      'Theo dõi tiến trình ở trang Tổng quan.')
            return redirect('quantri:dashboard')
        except BusyError as e:
            messages.error(request, str(e))
    return render(request, 'quantri/upload.html', ctx)


# [SUA-CHI-SO] Trang /manage/indicators/: GẮN / GỠ chỉ số trên WebGIS KHÔNG cần sửa code.
# Gỡ -> lưu dòng enabled=False vào bảng quantri_indicatorsetting -> api.enabled_indicators() bỏ chỉ số đó
# -> WebGIS không còn hiện chỉ số đó (ô chọn, bản đồ, biểu đồ, API đều từ chối).
# ---------------- Bật/tắt chỉ số ----------------
@admin_required
def indicators(request):
    if request.method == 'POST':
        ind = request.POST.get('indicator', '')
        if ind in INDICATORS:
            enabled = request.POST.get('enabled') == '1'
            # Không cho gỡ hết: luôn giữ ít nhất 1 chỉ số
            if not enabled and IndicatorSetting.objects.filter(enabled=False).count() >= len(INDICATORS) - 1:
                messages.error(request, 'Phải giữ ít nhất 1 chỉ số được bật')
            else:
                # Lưu cấu hình bật/tắt rồi đổi phiên bản dữ liệu để WebGIS cập nhật ngay
                IndicatorSetting.objects.update_or_create(indicator=ind, defaults={'enabled': enabled,
                                                                                   'updated_by': request.user})
                bump_data_version()
                messages.success(request, f'{"Đã bật" if enabled else "Đã gỡ"} {INDICATORS[ind]["name"]} trên WebGIS')
        return redirect('quantri:indicators')
    # Danh sách chỉ số + trạng thái bật/tắt để hiện trên trang
    off = set(IndicatorSetting.objects.filter(enabled=False).values_list('indicator', flat=True))
    items = [{'id': k, **v, 'enabled': k not in off} for k, v in INDICATORS.items()]
    return render(request, 'quantri/indicators.html', {'items': items, 'nav': 'indicators'})


# ---------------- Tài khoản ----------------
# Trang /manage/users/: danh sách tài khoản + form tạo tài khoản mới
@admin_required
def users(request):
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        role = request.POST.get('role')
        try:
            # Kiểm tra tên đăng nhập, trùng tên, vai trò, độ mạnh mật khẩu rồi tạo tài khoản
            if not re.fullmatch(r'[\w.@+-]{3,150}', username):
                raise ValidationError('Tên đăng nhập 3-150 ký tự, chỉ gồm chữ, số và . @ + - _')
            if User.objects.filter(username__iexact=username).exists():
                raise ValidationError('Tên đăng nhập đã tồn tại')
            if role not in dict(ROLES):
                raise ValidationError('Vai trò không hợp lệ')
            validate_password(password, User(username=username))
            u = User.objects.create_user(username=username, password=password,
                                         first_name=request.POST.get('full_name', '').strip()[:150])
            set_role(u, role)
            messages.success(request, f'Đã tạo tài khoản {username} ({role})')
            return redirect('quantri:users')
        except ValidationError as e:
            messages.error(request, ' '.join(vi_errors(e.messages)))
    rows = [{'u': u, 'role': role_of(u)} for u in User.objects.order_by('username').prefetch_related('groups')]
    return render(request, 'quantri/users.html', {'rows': rows, 'roles': ROLES, 'nav': 'users',
                                                  'form': request.POST if request.method == 'POST' else {}})


# Các thao tác trên 1 tài khoản: đổi vai trò, khóa/mở khóa, xóa, đặt lại mật khẩu
@admin_required
@require_POST
def user_action(request, pk):
    u = get_object_or_404(User, pk=pk)
    action = request.POST.get('action')
    # Bảo vệ: không sửa superuser, không tự hạ quyền/khóa chính mình
    if u.is_superuser and not request.user.is_superuser:
        messages.error(request, 'Không được sửa tài khoản quản trị cấp cao (superuser)')
    elif u == request.user and action in ('role', 'toggle', 'delete'):
        messages.error(request, 'Không tự đổi vai trò hoặc khóa chính mình (tránh mất quyền quản trị)')
    elif action == 'role' and request.POST.get('role') in dict(ROLES):
        set_role(u, request.POST['role'])
        messages.success(request, f'{u.username}: vai trò mới là {request.POST["role"]}')
    elif action == 'toggle':
        u.is_active = not u.is_active
        u.save(update_fields=['is_active'])
        messages.success(request, f'{u.username}: {"đã mở khóa" if u.is_active else "đã khóa"}')
    elif action == 'delete':
        if u == request.user:
            messages.error(request, 'Không tự xóa tài khoản của mình')
        else:
            name = u.username
            u.delete()
            messages.success(request, f'Đã xóa tài khoản {name}')
    elif action == 'password':
        try:
            validate_password(request.POST.get('password', ''), u)
            u.set_password(request.POST['password'])
            u.save(update_fields=['password'])
            messages.success(request, f'Đã đặt mật khẩu mới cho {u.username}')
        except ValidationError as e:
            messages.error(request, ' '.join(vi_errors(e.messages)))
    return redirect('quantri:users')
