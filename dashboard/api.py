# ==========================================================================================
# FILE: dashboard/api.py   -   "BỘ NÃO DỮ LIỆU" CỦA WEBGIS (chạy ở MÁY CHỦ)
# Vai trò : nhận yêu cầu từ trình duyệt (app.js gọi /api/...), truy vấn PostgreSQL, trả về JSON.
# Ai gọi  : dashboard/urls.py ánh xạ mỗi đường dẫn /api/xxx/ tới 1 hàm trong file này.
# MỤC LỤC:
#   1. INDICATORS ........ DANH SÁCH 10 CHỈ SỐ  <- thêm/bớt/đổi tên/đổi đơn vị chỉ số thì sửa ĐÂY
#   2. rows, scalar, ym, rnd ............ hàm tiện ích chạy SQL, định dạng tháng, làm tròn
#   3. data_version, cached, enabled_indicators ... bộ nhớ đệm + chỉ số đang bật
#   4. p_indicator, p_mode, p_month ... đọc & kiểm tra tham số người dùng gửi lên
#   5. health, meta, cells, district_shapes, values, series, forecast, validation, ranking, locate
#   6. export_csv ............................... xuất báo cáo CSV (bắt buộc đăng nhập)
# TÌM NHANH: tìm chữ [SUA-CHI-SO] trong cả dự án (Ctrl+Shift+F) để thấy mọi chỗ liên quan tới chỉ số.
# ==========================================================================================
# api.py - các endpoint JSON của WebGIS (đặc tả ở mục 9c file bàn giao).
# Truy vấn bằng SQL thuần qua connection.cursor(); tên cột chỉ lấy từ danh sách trắng INDICATORS,
# giá trị người dùng luôn truyền qua tham số %s (không ghép chuỗi), nên tránh được SQL injection.
# Thư viện chuẩn Python: csv/io (tạo file CSV trong bộ nhớ), json, math (kiểm tra NaN),
# re (biểu thức chính quy để kiểm tra dạng tháng), time (đo thời gian cho bộ đệm), date, wraps (dùng khi viết decorator)
import csv
import io
import json
import math
import re
import time
from datetime import date
from functools import wraps

# Thư viện Django: cache (bộ nhớ đệm), connection (kết nối CSDL để chạy SQL thuần),
# HttpResponse/JsonResponse (trả kết quả về trình duyệt), require_GET (chỉ cho phép phương thức GET)
from django.core.cache import cache
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_GET

# [SUA-CHI-SO] ===== DANH SÁCH CHỈ SỐ - NGUỒN GỐC DUY NHẤT CHO GIAO DIỆN =====
# Mỗi dòng = 1 chỉ số. Thứ tự các dòng = thứ tự trong ô chọn "Lớp dữ liệu" trên WebGIS.
#   'col'      : tên cột trong bảng observation/district_month của PostgreSQL
#   'name'     : tên hiển thị trên giao diện
#   'unit'     : đơn vị (để '' nếu không có đơn vị)
#   'landsat'  : True = lấy từ ảnh Landsat (có ô 'quan sát thật'/'nội suy'); False = vệ tinh khác / ERA5
#   'decimals' : số chữ số thập phân khi hiển thị
#   'forecast' : True = có dự báo
# VÍ DỤ - MUỐN BỎ LST KHỎI WEBGIS:
#   Cách 1 (không sửa code): đăng nhập admin -> Quản trị -> "Chỉ số" (/manage/indicators/) -> Gỡ LST.
#   Cách 2 (sửa code): thêm dấu # ở đầu dòng 'LST': {...} bên dưới -> LST biến mất khỏi ô chọn, bản đồ, biểu đồ, API.
#     Trợ lý AI (dashboard/ai_assistant.py) và app.js đều tự chuyển sang chỉ số đầu tiên còn lại nên không lỗi.
#     Riêng lệnh tự kiểm tra check_api.py dùng indicator=LST nên các dòng đó sẽ báo ✗ (đổi LST thành chỉ số khác).
# Thứ tự hiển thị; col = tên cột trong bảng observation và district_month
INDICATORS = {
    'UTFVI': {'col': 'utfvi', 'name': 'Chỉ số sinh thái nhiệt (UTFVI)', 'unit': '', 'landsat': True, 'decimals': 4, 'forecast': True},
    'LST': {'col': 'lst', 'name': 'Nhiệt độ bề mặt (LST)', 'unit': '°C', 'landsat': True, 'decimals': 1, 'forecast': True},
    'NDVI': {'col': 'ndvi', 'name': 'Chỉ số thực vật (NDVI)', 'unit': '', 'landsat': True, 'decimals': 3, 'forecast': True},
    'NDBI': {'col': 'ndbi', 'name': 'Chỉ số xây dựng (NDBI)', 'unit': '', 'landsat': True, 'decimals': 3, 'forecast': True},
    'TVDI': {'col': 'tvdi', 'name': 'Chỉ số hạn khô (TVDI)', 'unit': '', 'landsat': True, 'decimals': 3, 'forecast': True},
    'NO2': {'col': 'no2', 'name': 'NO₂ tầng đối lưu', 'unit': 'µmol/m²', 'landsat': False, 'decimals': 1, 'forecast': True},
    'CO': {'col': 'co', 'name': 'CO', 'unit': 'mmol/m²', 'landsat': False, 'decimals': 1, 'forecast': True},
    'AOD': {'col': 'aod', 'name': 'Độ dày quang học sol khí (AOD)', 'unit': '', 'landsat': False, 'decimals': 3, 'forecast': True},
    'T2M': {'col': 't2m', 'name': 'Nhiệt độ không khí (T2M)', 'unit': '°C', 'landsat': False, 'decimals': 1, 'forecast': True},
    'PRECIP': {'col': 'precip', 'name': 'Lượng mưa (PRECIP)', 'unit': 'mm/tháng', 'landsat': False, 'decimals': 0, 'forecast': True},
}
# Các kiểu hiển thị ở chế độ Dự báo: forecast = giá trị dự báo; climatology = khí hậu (TB cùng tháng 2020-2025);
# diff = dự báo trừ khí hậu
FORECAST_VIEWS = ('forecast', 'climatology', 'diff')
TRAIN_END = '2025-12'           # trùng ingest/config.py TRAIN_END: 01/2020-12/2025 là lịch sử cố định để huấn luyện
# UTFVI chia 6 mức (1..6); mức >= 4 được coi là 'mạnh' khi tính tỉ lệ ô cảnh báo
STRONG_UTFVI_CLASS = 4          # từ mức "Mạnh" trở lên
# [SUA-GIAO-DIEN] Quận ít hơn 10 ô bị đánh dấu * (kém tin cậy) ở bảng xếp hạng
SMALL_DISTRICT_CELLS = 10       # quận dưới 10 ô: trung bình kém tin cậy
# Thời gian giữ dữ liệu trong bộ đệm: 3600 giây = 1 giờ
CACHE_SECONDS = 3600


# Lỗi tham số do người dùng gửi sai (vd indicator=ABC) -> trả mã 400 kèm câu thông báo
class ParamError(Exception):
    pass


# Decorator @api: bọc mọi endpoint bên dưới (thấy chữ @api phía trên hàm nào thì hàm đó dùng nó)
def api(view):
    """Chỉ nhận GET; lỗi tham số trả JSON 400."""
    @require_GET
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except ParamError as e:
            return JsonResponse({'error': str(e)}, status=400)
    return wrapper


# rows(sql, params): chạy câu SQL, trả về danh sách dict {tên_cột: giá_trị} cho từng dòng.
# Giá trị truyền riêng qua %s (không ghép chuỗi) -> chống SQL injection.
def rows(sql, params=()):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        # Lấy tên các cột của kết quả truy vấn
        cols = [c[0] for c in cur.description]
        # Ghép tên cột với giá trị của từng dòng thành dict
        return [dict(zip(cols, r)) for r in cur.fetchall()]


# scalar(sql): chạy SQL trả về đúng 1 giá trị (ô đầu tiên của dòng đầu tiên), vd SELECT count(*)
def scalar(sql, params=()):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()[0]


# ym(d): đổi ngày thành chuỗi 'YYYY-MM' (vd date(2025, 1, 1) -> '2025-01')
def ym(d):
    return d.strftime('%Y-%m')


# rnd(v, decimals): làm tròn số; None hoặc NaN -> None (JSON thành null, giao diện hiện '—')
def rnd(v, decimals):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return round(float(v), decimals)


# ---------------- Dữ liệu ít thay đổi (đệm trong bộ nhớ) ----------------
# Khi admin nạp tháng mới (lệnh update_data, chạy ở tiến trình khác), app_meta.data_version đổi.
# Các mục đệm phụ thuộc dữ liệu gắn kèm phiên bản này trong tên khóa, nên web tự lấy số mới
# (kiểm tra phiên bản tối đa mỗi VERSION_CHECK_SECONDS giây, chỉ là 1 truy vấn rất nhẹ).
VERSION_CHECK_SECONDS = 10
_version = {'value': None, 'checked': 0.0}


# data_version(): đọc 'phiên bản dữ liệu' trong bảng app_meta (tối đa 10 giây đọc lại 1 lần)
def data_version():
    now = time.monotonic()
    if now - _version['checked'] > VERSION_CHECK_SECONDS:
        _version['value'] = scalar("SELECT value->>'data_version' FROM app_meta WHERE key = 'meta'") or '0'
        _version['checked'] = now
    return _version['value']


# cached(key, fn): lấy từ bộ đệm; chưa có thì gọi fn() rồi lưu lại. Tên khóa gắn phiên bản dữ liệu
# -> có dữ liệu mới thì tự dùng khóa mới (không bị hiện số cũ).
def cached(key, fn):
    return cache.get_or_set(f'{key}@{data_version()}', fn, CACHE_SECONDS)


def bump_data_version():
    """Gọi sau khi admin đổi cấu hình (bật/tắt chỉ số): mọi tiến trình web lấy lại dữ liệu mới."""
    with connection.cursor() as cur:
        cur.execute("""UPDATE app_meta SET value = jsonb_set(value::jsonb, '{data_version}',
                       to_jsonb(to_char(clock_timestamp(), 'YYYY-MM-DD"T"HH24:MI:SS.US'))) WHERE key = 'meta'""")
    _version['checked'] = 0.0


# [SUA-CHI-SO] Chỉ số đang BẬT = INDICATORS trừ các chỉ số admin đã TẮT ở trang /manage/indicators/.
# Đây là cách ẩn 1 chỉ số mà KHÔNG cần sửa code.
def enabled_indicators():
    """Danh sách chỉ số đang bật (bảng quantri_indicatorsetting; không có dòng = bật)."""
    def load():
        off = set()
        # Nếu bảng cấu hình chưa tồn tại (chưa chạy migrate) thì coi như bật hết
        if scalar("SELECT to_regclass('quantri_indicatorsetting') IS NOT NULL"):     # chưa migrate: bật hết
            off = {r['indicator'] for r in rows('SELECT indicator FROM quantri_indicatorsetting WHERE NOT enabled')}
        # Giữ đúng thứ tự trong INDICATORS, bỏ những chỉ số bị tắt
        return [k for k in INDICATORS if k not in off]
    return cached('enabled_indicators', load)


# app_meta(): thông tin chung lưu ở bảng app_meta (tháng thiếu Landsat, ngưỡng UTFVI, tên mức UTFVI...)
def app_meta():
    # Django tắt việc psycopg2 tự giải mã jsonb nên giá trị về dạng chuỗi
    def load():
        v = scalar("SELECT value FROM app_meta WHERE key = 'meta'")
        return json.loads(v) if isinstance(v, str) else (v or {})
    return cached('app_meta', load)


# history_months(): danh sách các tháng đã có dữ liệu quan trắc (bảng observation), tăng dần
def history_months():
    return cached('history_months', lambda: [
        r['obs_month'] for r in rows('SELECT DISTINCT obs_month FROM observation ORDER BY 1')])


def forecast_months():
    """{tháng: horizon} (horizon nhỏ nhất trong các chỉ số; ERA5 có thể có tầm lớn hơn vì phát hành trễ)"""
    return cached('forecast_months', lambda: {
        r['target_month']: r['horizon']
        for r in rows('SELECT target_month, min(horizon) AS horizon FROM forecast GROUP BY 1 ORDER BY 1')})


def forecast_indicators():
    """Các chỉ số đang có dự báo (admin chọn ở trang Dự báo theo yêu cầu)."""
    return cached('forecast_indicators', lambda: [r['indicator'] for r in rows('SELECT DISTINCT indicator FROM forecast')])


MODEL_HORIZON = 4      # tầm 1-4 tháng: XGBoost đã kiểm định; xa hơn: đường cơ sở khí hậu


def horizon_reliability(ind, horizon):
    """Độ tin cậy theo tầm. Tầm > 4 tháng không có trong bảng reliability -> nhãn độ tin cậy thấp."""
    if horizon is not None and horizon > MODEL_HORIZON:
        return {'horizon': horizon, 'rmse_model': None, 'rmse_climatology': None, 'vs_climatology_pct': 0.0,
                'err_q10': None, 'err_q90': None,
                'reliability': 'Độ tin cậy thấp (tầm xa: dùng đường cơ sở khí hậu)'}
    rel = reliability_rows(ind, horizon)
    return rel[0] if rel else None


# districts(): danh sách quận/huyện (mã, tên, số ô), sắp theo tên
def districts():
    return cache.get_or_set('districts', lambda: rows(
        'SELECT district_id, name_vi, n_cells FROM district ORDER BY name_vi'), CACHE_SECONDS)


def history_range(ind):
    """Phân vị 2% và 98% trên toàn bộ lịch sử (chỉ số Landsat: chỉ ô quan sát thật), để thang màu cố định."""
    spec = INDICATORS[ind]
    # Chỉ số Landsat chỉ lấy ô có ảnh thật (observed = true), không lấy ô nội suy
    where = 'WHERE observed' if spec['landsat'] else ''

    def compute():
        lo, hi = scalar(f"SELECT percentile_cont(ARRAY[0.02, 0.98]) WITHIN GROUP (ORDER BY {spec['col']}) "
                        f"FROM observation {where}")
        return [lo, hi]
    return cached(f'range_{ind}', compute)


def classify_utfvi(v):
    """Mức UTFVI 1..6 theo ngưỡng trong app_meta: <=0 là 1, (0; 0,005] là 2, ..., >0,02 là 6."""
    if v is None:
        return None
    k = 1
    for t in app_meta().get('utfvi_thresholds', [0, 0.005, 0.01, 0.015, 0.02]):
        if v > t:
            k += 1
    return k


# ---------------- Đọc và kiểm tra tham số ----------------
# [SUA-CHI-SO] Kiểm tra tham số indicator: chỉ chấp nhận chỉ số ĐANG BẬT -> chỉ số đã gỡ sẽ bị từ chối (lỗi 400)
def p_indicator(request):
    ind = request.GET.get('indicator', '').upper()
    on = enabled_indicators()
    if ind not in on:
        raise ParamError(f'indicator phải là một trong: {", ".join(on)}')
    return ind


# mode: history = lịch sử quan trắc; forecast = dự báo
def p_mode(request):
    mode = request.GET.get('mode', 'history')
    if mode not in ('history', 'forecast'):
        raise ParamError('mode phải là history hoặc forecast')
    return mode


# month: phải đúng dạng YYYY-MM VÀ nằm trong danh sách tháng có dữ liệu (allowed)
def p_month(request, allowed):
    s = request.GET.get('month', '')
    m = re.fullmatch(r'(\d{4})-(\d{2})', s)
    if not m:
        raise ParamError('month phải có dạng YYYY-MM')
    d = date(int(m.group(1)), int(m.group(2)), 1) if 1 <= int(m.group(2)) <= 12 else None
    if d not in allowed:
        raise ParamError(f'Không có dữ liệu cho tháng {s}')
    return d


# view (chỉ dùng khi mode=forecast): forecast / climatology / diff
def p_view(request):
    view = request.GET.get('view', 'forecast')
    if view not in FORECAST_VIEWS:
        raise ParamError(f'view phải là một trong: {", ".join(FORECAST_VIEWS)}')
    return view


# district: 'all' = toàn thành phố (trả None), hoặc mã quận hợp lệ
def p_district(request):
    s = request.GET.get('district', 'all')
    if s == 'all':
        return None
    if not s.isdigit() or int(s) not in {d['district_id'] for d in districts()}:
        raise ParamError('district phải là "all" hoặc district_id hợp lệ')
    return int(s)


# Đọc cờ bật/tắt dạng ?observed_only=1
def p_flag(request, name):
    return request.GET.get(name, '0') in ('1', 'true', 'yes')


# Đọc bảng reliability: độ tin cậy dự báo theo tầm 1-4 tháng của 1 chỉ số
def reliability_rows(ind, horizon=None):
    sql = ('SELECT horizon, rmse_model, rmse_climatology, vs_climatology_pct, err_q10, err_q90, reliability '
           'FROM reliability WHERE indicator = %s')
    params = [ind]
    if horizon is not None:
        sql += ' AND horizon = %s'
        params.append(horizon)
    return rows(sql + ' ORDER BY horizon', params)


# Mỗi hàm dưới đây = 1 đường dẫn API (xem dashboard/urls.py). Trình duyệt gọi qua app.js.
# ---------------- Endpoint ----------------
# GET /api/health/ : kiểm tra CSDL còn hoạt động, đếm số dòng các bảng (hiện ở tab Giới thiệu)
@api
def health(request):
    counts = {t: scalar(f'SELECT count(*) FROM {t}') for t in
              ('district', 'grid_cell', 'observation', 'forecast', 'validation_2026', 'reliability', 'district_month')}
    return JsonResponse({'postgis': scalar('SELECT postgis_lib_version()'),
                         'postgresql': scalar('SHOW server_version'), 'rows': counts})


# GET /api/meta/ : thông tin khởi tạo giao diện - app.js gọi ĐẦU TIÊN khi mở trang.
# [SUA-CHI-SO] Danh sách chỉ số trong ô 'Lớp dữ liệu' lấy từ đây (chỉ gồm chỉ số đang bật).
@api
def meta(request):
    m = app_meta()
    fc_inds = set(forecast_indicators())
    return JsonResponse({
        # Mỗi chỉ số gửi cho giao diện: id, tên, đơn vị, có phải Landsat, số thập phân, có dự báo không
        'indicators': [{'id': k, 'name': v['name'], 'unit': v['unit'], 'landsat': v['landsat'],
                        'decimals': v['decimals'], 'forecast': v.get('forecast', True) and k in fc_inds}
                       for k, v in INDICATORS.items() if k in enabled_indicators()],
        'history_months': [ym(d) for d in history_months()],
        'forecast_months': [{'month': ym(d), 'horizon': h} for d, h in forecast_months().items()],
        'districts': [{'id': d['district_id'], 'name': d['name_vi'], 'n_cells': d['n_cells']} for d in districts()],
        'small_district_cells': SMALL_DISTRICT_CELLS,
        'train_end': TRAIN_END,             # lịch sử cố định (tập huấn luyện) đến tháng này
        'model_horizon': MODEL_HORIZON,     # tầm XGBoost; xa hơn là đường cơ sở khí hậu
        'meta': m,
    })


# Trả chuỗi GeoJSON đã tạo sẵn bằng SQL (có bộ đệm)
def geojson_response(cache_key, sql):
    text = cache.get_or_set(cache_key, lambda: scalar(sql), CACHE_SECONDS)
    return HttpResponse(text, content_type='application/geo+json; charset=utf-8')


# GET /api/cells/ : hình học 1.981 ô lưới 1 km (GeoJSON) - tải 1 lần để vẽ lưới trên bản đồ
@api
def cells(request):
    return geojson_response('geo_cells', """
        SELECT json_build_object('type', 'FeatureCollection', 'features', json_agg(json_build_object(
                   'type', 'Feature',
                   'geometry', ST_AsGeoJSON(c.geom, 5)::json,
                   'properties', json_build_object('cell_id', c.cell_id, 'district_id', c.district_id,
                                                   'district', d.name_vi)) ORDER BY c.cell_id))::text
        FROM grid_cell c JOIN district d USING (district_id)""")


# GET /api/districts/ : ranh giới quận/huyện (GeoJSON)
@api
def district_shapes(request):
    return geojson_response('geo_districts', """
        SELECT json_build_object('type', 'FeatureCollection', 'features', json_agg(json_build_object(
                   'type', 'Feature',
                   'geometry', ST_AsGeoJSON(geom, 5)::json,
                   'properties', json_build_object('district_id', district_id, 'name', name_vi,
                                                   'n_cells', n_cells)) ORDER BY name_vi))::text
        FROM district""")


def month_values(mode, ind, month, view, observed_only):
    """Giá trị theo ô của một tháng: danh sách (cell_id, giá trị, mức UTFVI)."""
    spec = INDICATORS[ind]
    out = []
    # Chế độ Lịch sử: đọc bảng observation (cột của chỉ số lấy từ INDICATORS[ind]['col'])
    if mode == 'history':
        for r in rows(f"SELECT cell_id, {spec['col']} AS v, utfvi_class AS k, observed "
                      f"FROM observation WHERE obs_month = %s", [month]):
            # Bỏ ô nội suy khi người dùng tick 'Chỉ hiển thị ô có ảnh Landsat quan sát thật'
            if observed_only and spec['landsat'] and not r['observed']:
                continue
            out.append((r['cell_id'], r['v'], r['k'] if ind == 'UTFVI' else None))
    # Chế độ Dự báo: đọc bảng forecast
    else:
        for r in rows('SELECT cell_id, forecast, climatology, utfvi_class FROM forecast '
                      'WHERE indicator = %s AND target_month = %s', [ind, month]):
            if view == 'forecast':
                out.append((r['cell_id'], r['forecast'], r['utfvi_class'] if ind == 'UTFVI' else None))
            elif view == 'climatology':
                out.append((r['cell_id'], r['climatology'],
                            classify_utfvi(r['climatology']) if ind == 'UTFVI' else None))
            elif r['forecast'] is not None and r['climatology'] is not None:
                out.append((r['cell_id'], r['forecast'] - r['climatology'], None))
    # Bỏ các ô không có giá trị
    return [x for x in out if x[1] is not None]


# GET /api/values/?mode=&indicator=&month=[&view=] : giá trị từng ô của 1 tháng -> dùng TÔ MÀU BẢN ĐỒ
@api
def values(request):
    mode, ind = p_mode(request), p_indicator(request)
    spec = INDICATORS[ind]
    month = p_month(request, history_months() if mode == 'history' else forecast_months())
    view = p_view(request) if mode == 'forecast' else None
    observed_only = p_flag(request, 'observed_only')
    data = month_values(mode, ind, month, view, observed_only)

    # Chế độ chênh lệch: thang màu đối xứng quanh 0
    if view == 'diff':
        diffs = sorted(abs(v) for _, v, _ in data)
        half = diffs[int(0.98 * (len(diffs) - 1))] if diffs else 0
        value_range, diverging = [-half, half], True
    # Các chế độ khác: thang màu theo phân vị 2-98% toàn bộ lịch sử
    else:
        value_range, diverging = history_range(ind), False

    # Số chữ số làm tròn khi gửi = số thập phân hiển thị + 2
    dec = spec['decimals'] + 2
    resp = {
        'mode': mode, 'indicator': ind, 'month': ym(month), 'view': view,
        'name': spec['name'], 'unit': spec['unit'], 'decimals': spec['decimals'],
        'values': {c: rnd(v, dec) for c, v, _ in data},
        'classes': {c: k for c, _, k in data if k is not None} if ind == 'UTFVI' and view != 'diff' else None,
        'range': [rnd(x, dec) for x in value_range], 'diverging': diverging,
        'n_cells': len(data),
        'landsat_missing': spec['landsat'] and mode == 'history' and ym(month) in app_meta().get(
            'months_without_landsat', []),
        # ERA5-Land phát hành trễ: tháng đã có Landsat nhưng chưa có T2M, lượng mưa -> giao diện ghi "chưa có"
        'era5_missing': ind in ('T2M', 'PRECIP') and mode == 'history' and ym(month) in app_meta().get(
            'months_without_era5', []),
    }
    # Chế độ dự báo: thêm tầm dự báo, phương pháp (XGBoost hay khí hậu), độ tin cậy
    if mode == 'forecast':
        h = scalar('SELECT min(horizon) FROM forecast WHERE indicator = %s AND target_month = %s', [ind, month])
        resp['has_forecast'] = h is not None      # False: chỉ số này đã có số thật cho tháng đó (ERA5 trễ hơn)
        resp['horizon'] = h if h is not None else forecast_months()[month]
        resp['method'] = 'xgb' if resp['horizon'] <= MODEL_HORIZON else 'climatology'
        resp['reliability'] = horizon_reliability(ind, resp['horizon'])
    return JsonResponse(resp)


def series_data(ind, district_id):
    """Chuỗi theo tháng của toàn thành phố và (nếu có) của một quận. Landsat: chỉ ô quan sát thật."""
    spec = INDICATORS[ind]
    col = spec['col']
    agg = f'avg({col}) FILTER (WHERE observed)' if spec['landsat'] else f'avg({col})'
    city = rows(f'SELECT obs_month, {agg} AS v, count(*) FILTER (WHERE observed) AS n_obs, count(*) AS n '
                f'FROM observation GROUP BY obs_month ORDER BY obs_month')
    dec = spec['decimals'] + 2
    out = {'months': [ym(r['obs_month']) for r in city],
           'city': [rnd(r['v'], dec) for r in city],
           'city_n_observed': [r['n_obs'] for r in city] if spec['landsat'] else None,
           'district': None, 'district_n_observed': None}
    if district_id is not None:
        # district_month (materialized view) đã lọc ô quan sát thật cho chỉ số Landsat
        dm = {r['obs_month']: r for r in rows(
            f'SELECT obs_month, {col} AS v, n_observed FROM district_month WHERE district_id = %s', [district_id])}
        out['district'] = [rnd(dm[m]['v'], dec) if m in dm else None for m in history_months()]
        if spec['landsat']:
            out['district_n_observed'] = [dm[m]['n_observed'] if m in dm else 0 for m in history_months()]
    return out


# GET /api/series/?indicator=&district= : chuỗi theo tháng -> BIỂU ĐỒ LỊCH SỬ
@api
def series(request):
    ind, district_id = p_indicator(request), p_district(request)
    spec = INDICATORS[ind]
    out = series_data(ind, district_id)
    out.update({'indicator': ind, 'name': spec['name'], 'unit': spec['unit'], 'decimals': spec['decimals'],
                'district_id': district_id,
                'months_without_landsat': app_meta().get('months_without_landsat', []) if spec['landsat'] else []})
    return JsonResponse(out)


def district_filter(district_id, alias):
    """Đoạn JOIN/WHERE lọc theo quận; trả (sql_join, sql_where, params)."""
    if district_id is None:
        return '', '', []
    return f'JOIN grid_cell c ON c.cell_id = {alias}.cell_id', 'AND c.district_id = %s', [district_id]


# GET /api/forecast/?indicator=&district= : dự báo trung bình theo tháng -> TAB DỰ BÁO
@api
def forecast(request):
    ind, district_id = p_indicator(request), p_district(request)
    spec = INDICATORS[ind]
    join, where, params = district_filter(district_id, 'f')
    # Lấy trung bình các ô theo từng tháng dự báo (lọc theo quận nếu có)
    fc = rows(f'SELECT f.target_month, f.horizon, min(f.method) AS method, min(f.issued_month) AS issued, '
              f'avg(f.forecast) AS forecast, avg(f.lower) AS lower, '
              f'avg(f.upper) AS upper, avg(f.climatology) AS climatology '
              f'FROM forecast f {join} WHERE f.indicator = %s {where} '
              f'GROUP BY f.target_month, f.horizon ORDER BY f.target_month', [ind] + params)
    hist = series_data(ind, district_id)
    key = 'district' if district_id is not None else 'city'
    dec = spec['decimals'] + 2
    return JsonResponse({
        'indicator': ind, 'name': spec['name'], 'unit': spec['unit'], 'decimals': spec['decimals'],
        'district_id': district_id,
        'forecast': [{'month': ym(r['target_month']), 'horizon': r['horizon'],
                      'method': r['method'] or ('xgb' if r['horizon'] <= MODEL_HORIZON else 'climatology'),
                      **{k: rnd(r[k], dec) for k in ('forecast', 'lower', 'upper', 'climatology')}} for r in fc],
        'issued': ym(fc[0]['issued']) if fc and fc[0]['issued'] else None,
        'model_horizon': MODEL_HORIZON,
        'history': {'months': hist['months'][-24:], 'values': hist[key][-24:]},
        'reliability': reliability_rows(ind),
        'interval_note': 'Khoảng dự báo là trung bình của khoảng theo từng ô (phân vị 10% và 90% của sai số '
                         'theo ô ở kiểm thử 2026, chỉ 8 tháng), nên rộng hơn sai số của giá trị trung bình. '
                         f'Từ tầm {MODEL_HORIZON + 1} tháng trở đi là đường cơ sở khí hậu (độ tin cậy thấp), '
                         f'khoảng lấy theo tầm {MODEL_HORIZON} tháng.',
    })


# GET /api/validation/?indicator=&district= : so sánh dự báo với số thật (từ 2026) -> TAB KIỂM ĐỊNH
@api
def validation(request):
    ind, district_id = p_indicator(request), p_district(request)
    spec = INDICATORS[ind]
    join, where, params = district_filter(district_id, 'v')
    base = f'FROM validation_2026 v {join} WHERE v.indicator = %s AND v.actual IS NOT NULL {where}'
    # Sai số theo từng tháng (RMSE = căn bậc hai của trung bình bình phương sai số)
    monthly = rows(f'SELECT v.obs_month, avg(v.actual) AS actual, avg(v.forecast) AS forecast, '
                   f'avg(v.climatology) AS climatology, count(*) AS n, '
                   f'sqrt(avg((v.forecast - v.actual) ^ 2)) AS rmse_model, '
                   f'sqrt(avg((v.climatology - v.actual) ^ 2)) AS rmse_clim {base} '
                   f'GROUP BY v.obs_month ORDER BY v.obs_month', [ind] + params)
    # Chỉ số tổng hợp cả giai đoạn: RMSE, MAE, R² của mô hình và của khí hậu
    m = rows(f"""
        WITH x AS (SELECT v.actual, v.forecast, v.climatology {base}),
             mean AS (SELECT avg(actual) AS a FROM x)
        SELECT count(*) AS n,
               sqrt(avg((forecast - actual) ^ 2)) AS rmse_model, avg(abs(forecast - actual)) AS mae_model,
               sqrt(avg((climatology - actual) ^ 2)) AS rmse_clim, avg(abs(climatology - actual)) AS mae_clim,
               1 - sum((forecast - actual) ^ 2) / nullif(sum((actual - mean.a) ^ 2), 0) AS r2_model,
               1 - sum((climatology - actual) ^ 2) / nullif(sum((actual - mean.a) ^ 2), 0) AS r2_clim
        FROM x, mean GROUP BY mean.a""", [ind] + params)
    metrics = m[0] if m else {'n': 0}          # chưa có tháng nào được kiểm định
    if metrics.get('rmse_model') and metrics.get('rmse_clim'):
        metrics['vs_climatology_pct'] = (metrics['rmse_model'] / metrics['rmse_clim'] - 1) * 100
    dec = spec['decimals'] + 2
    return JsonResponse({
        'indicator': ind, 'name': spec['name'], 'unit': spec['unit'], 'decimals': spec['decimals'],
        'district_id': district_id,
        'months': [ym(r['obs_month']) for r in monthly],
        'actual': [rnd(r['actual'], dec) for r in monthly],
        'forecast': [rnd(r['forecast'], dec) for r in monthly],
        'climatology': [rnd(r['climatology'], dec) for r in monthly],
        'n': [r['n'] for r in monthly],
        'rmse_model': [rnd(r['rmse_model'], dec) for r in monthly],
        'rmse_clim': [rnd(r['rmse_clim'], dec) for r in monthly],
        'metrics': {k: (rnd(v, 6) if k != 'n' else v) for k, v in metrics.items()},
        'note': 'Dự báo trước 1 tháng. Chỉ số Landsat chỉ tính trên ô-tháng quan sát thật. '
                'RMSE, MAE, R² tính ở mức ô-tháng.',
    })


# GET /api/ranking/ : xếp hạng quận theo giá trị trung bình (giao diện hiện tự tính trong app.js renderRanking)
@api
def ranking(request):
    mode, ind = p_mode(request), p_indicator(request)
    spec = INDICATORS[ind]
    month = p_month(request, history_months() if mode == 'history' else forecast_months())
    view = p_view(request) if mode == 'forecast' else None
    observed_only = p_flag(request, 'observed_only')
    data = month_values(mode, ind, month, view, observed_only)

    # Bảng tra: ô -> quận
    cell_district = cache.get_or_set('cell_district', lambda: {
        r['cell_id']: r['district_id'] for r in rows('SELECT cell_id, district_id FROM grid_cell')}, CACHE_SECONDS)
    acc = {}
    # Cộng dồn tổng và số ô theo từng quận
    for c, v, k in data:
        a = acc.setdefault(cell_district[c], {'sum': 0.0, 'n': 0, 'strong': 0, 'n_class': 0})
        a['sum'] += v
        a['n'] += 1
        if k is not None:
            a['n_class'] += 1
            a['strong'] += k >= STRONG_UTFVI_CLASS

    out = []
    for d in districts():
        a = acc.get(d['district_id'])
        out.append({
            'district_id': d['district_id'], 'name': d['name_vi'], 'n_cells': d['n_cells'],
            'n_values': a['n'] if a else 0,
            'mean': rnd(a['sum'] / a['n'], spec['decimals'] + 2) if a else None,
            'strong_share': (a['strong'] / a['n_class'] if a and a['n_class'] else None) if ind == 'UTFVI' else None,
            'small': d['n_cells'] < SMALL_DISTRICT_CELLS,
        })
    # Sắp giảm dần theo giá trị trung bình (quận không có số đứng cuối)
    out.sort(key=lambda r: (r['mean'] is None, -(r['mean'] or 0)))
    return JsonResponse({'mode': mode, 'indicator': ind, 'month': ym(month), 'view': view,
                         'name': spec['name'], 'unit': spec['unit'], 'decimals': spec['decimals'],
                         'districts': out})


# GET /api/locate/?lon=&lat= : tìm ô lưới/quận chứa 1 điểm tọa độ (PostGIS ST_Contains)
@api
def locate(request):
    try:
        lon, lat = float(request.GET['lon']), float(request.GET['lat'])
    except (KeyError, ValueError):
        raise ParamError('lon và lat phải là số')
    r = rows('SELECT c.cell_id, d.district_id, d.name_vi FROM grid_cell c JOIN district d USING (district_id) '
             'WHERE ST_Contains(c.geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326)) LIMIT 1', [lon, lat])
    if not r:
        return JsonResponse({'found': False})
    return JsonResponse({'found': True, 'cell_id': r[0]['cell_id'], 'district_id': r[0]['district_id'],
                         'district': r[0]['name_vi']})


# ---------------- Xuất báo cáo CSV (bắt buộc đăng nhập) ----------------
@require_GET
def export_csv(request):
    """Xuất giá trị theo ô của đúng lựa chọn trên bản đồ (chế độ, chỉ số, tháng, khu vực) ra CSV.
    Người xem chưa đăng nhập vẫn xem được WebGIS, nhưng muốn tải dữ liệu phải có tài khoản:
    kiểm tra ngay tại máy chủ (401), không chỉ ẩn nút trên giao diện."""
    # Chưa đăng nhập -> 401 (giao diện hiện hộp thoại Đăng nhập/Đăng ký)
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Cần đăng nhập để xuất báo cáo CSV', 'login': '/dang-nhap/',
                             'signup': '/dang-ky/'}, status=401)
    try:
        mode, ind = p_mode(request), p_indicator(request)
        month = p_month(request, history_months() if mode == 'history' else forecast_months())
        view = p_view(request) if mode == 'forecast' else None
        district_id = p_district(request)
    except ParamError as e:
        return JsonResponse({'error': str(e)}, status=400)
    spec = INDICATORS[ind]
    # Giá trị theo ô (dùng lại month_values giống bản đồ)
    data = {c: v for c, v, _ in month_values(mode, ind, month, view, p_flag(request, 'observed_only'))}
    info = rows('SELECT c.cell_id, c.lon, c.lat, c.district_id, d.name_vi FROM grid_cell c '
                'JOIN district d USING (district_id) ORDER BY c.cell_id')
    extra = {}
    if mode == 'history':
        extra = {r['cell_id']: r['observed'] for r in rows(
            'SELECT cell_id, observed FROM observation WHERE obs_month = %s', [month])}
    else:
        extra = {r['cell_id']: (r['horizon'], r['method']) for r in rows(
            'SELECT cell_id, horizon, method FROM forecast WHERE indicator = %s AND target_month = %s', [ind, month])}
    mode_txt = 'Lịch sử quan trắc' if mode == 'history' else {
        'forecast': 'Dự báo', 'climatology': 'Khí hậu theo tháng', 'diff': 'Chênh dự báo - khí hậu'}[view]
    buf = io.StringIO()
    w = csv.writer(buf)
    # Dòng đầu tiên của file: thông tin mô tả
    w.writerow(['# WebGIS Môi trường TP.HCM', f'Chỉ số: {ind} - {spec["name"]}', f'Đơn vị: {spec["unit"] or "không"}',
                f'Tháng: {ym(month)}', f'Chế độ: {mode_txt}', f'Người xuất: {request.user.username}',
                f'Lúc: {date.today():%d/%m/%Y}'])
    # [SUA-GIAO-DIEN] Tên các cột trong file CSV - muốn đổi tên cột thì sửa ở đây
    head = ['ma_o', 'quan_huyen', 'kinh_do', 'vi_do', 'thang', 'chi_so', 'gia_tri']
    head += ['quan_sat_that'] if mode == 'history' else ['tam_du_bao_thang', 'phuong_phap']
    w.writerow(head)
    n = 0
    # Mỗi ô lưới 1 dòng (lọc theo quận nếu có chọn quận)
    for r in info:
        if district_id is not None and r['district_id'] != district_id:
            continue
        v = data.get(r['cell_id'])
        if v is None:
            continue
        row = [r['cell_id'], r['name_vi'], f"{r['lon']:.5f}", f"{r['lat']:.5f}", ym(month), ind,
               rnd(v, spec['decimals'] + 2)]
        if mode == 'history':
            row.append('có' if extra.get(r['cell_id']) else 'không (nội suy)' if spec['landsat'] else '')
        else:
            h, meth = extra.get(r['cell_id'], (None, None))
            row += [h, 'XGBoost' if meth == 'xgb' else 'Đường cơ sở khí hậu' if meth else '']
        w.writerow(row)
        n += 1
    # Tên file tải về, vd LST_2025-12_history.csv
    name = f'{ind}_{ym(month)}_{mode}{"" if district_id is None else "_q" + str(district_id)}.csv'
    # Ký tự BOM ở đầu giúp Excel đọc đúng tiếng Việt
    resp = HttpResponse('\ufeff' + buf.getvalue(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{name}"'
    resp['X-Rows'] = str(n)
    return resp
