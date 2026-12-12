# ==========================================================================================
# FILE: ingest/gee_fetch.py   -   TỰ LẤY DỮ LIỆU VỆ TINH từ Google Earth Engine (GEE)
# Hàm chính: fetch_month (lấy đủ chỉ số 1 tháng -> file GRID_YYYY_MM.csv), fetch_era5 (chỉ T2M, mưa)
# Cần đăng nhập GEE 1 lần trên máy: earthengine authenticate. Đổi dự án GEE: biến môi trường GEE_PROJECT.
# ==========================================================================================
# gee_fetch.py - TỰ LẤY dữ liệu tháng mới trực tiếp từ Google Earth Engine (GEE).
#
# Đây là code Colab (notebook 02_Monthly_Data: Cell 1 xử lý ảnh, Cell 4 xuất bảng theo tháng, Cell 7 ảnh ghép
# 3 tháng) chuyển sang chạy trên máy chủ. Khác biệt duy nhất: Colab "xuất ra Google Drive rồi tải về",
# còn ở đây kết quả được lấy THẲNG về máy (getInfo theo từng nhóm ô) và ghi thành đúng định dạng
# data/raw/monthly/GRID_YYYY_MM.csv (+ WIN_YYYY_MM.csv). Sau đó luồng cũ chạy tiếp: làm sạch -> ghi CSDL
# -> kiểm định -> dự báo lại. Vì vậy dữ liệu lấy tự động được xử lý GIỐNG HỆT dữ liệu 2020-2025.
#
# Cần (làm 1 lần): pip install earthengine-api ; earthengine authenticate (đăng nhập tài khoản Google có GEE).
# Hoặc dùng service account: đặt biến GEE_SERVICE_ACCOUNT_KEY = đường dẫn file khóa JSON.
import json
import os
import time
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import config as C

PROJECT_ID = os.environ.get('GEE_PROJECT', 'bamboo-magnet-470612-f8')       # như Cell 1 trên Colab
CELLS_FILE = C.BASE_DIR / 'data' / 'boundary' / 'CELLS_1km.csv'             # 1.982 ô (Cell 2)
CLOUD_STEPS = (30, 60, 90)          # Cell 1: thử ngưỡng mây 30%, nếu ít hơn 3 cảnh thì nới 60%, 90%
MIN_SCENES = 3
WIN_CLOUD_STEPS = (30, 50)          # Cell 7: ảnh ghép 3 tháng
WIN_MIN_SCENES = 5
COLS = ['LST', 'NDVI', 'NDBI', 'TVDI', 'UTFVI', 'NO2', 'CO', 'AOD', 'AER_AI', 'T2M', 'RH', 'PRECIP', 'WIND']
LS_COLS = ['LST', 'NDVI', 'NDBI', 'TVDI', 'UTFVI']
ERA5_COLS = ['T2M', 'RH', 'PRECIP', 'WIND']
# Chỉ lấy tháng đã kết thúc ít nhất LAG_DAYS ngày: Landsat L2, Sentinel-5P OFFL, MODIS cần vài ngày-vài tuần
# mới đủ ảnh trên GEE. Lấy quá sớm sẽ thiếu ảnh. ERA5-Land trễ 2-3 tháng (nếu chưa có -> ghi "chưa có").
LAG_DAYS = int(os.environ.get('GEE_LAG_DAYS', '15'))   # kiểm chứng 09/2026: lấy sớm thì NO2, AOD còn thiếu ảnh
CHUNK = 500                          # số ô mỗi lần lấy (tránh vượt giới hạn tính toán tương tác của GEE)

_ee = None
_ctx = {}


class GEEError(Exception):
    pass


# ---------------- Kết nối ----------------
def connect():
    """Khởi tạo Earth Engine 1 lần cho mỗi tiến trình. Báo lỗi tiếng Việt nếu chưa cài / chưa đăng nhập."""
    global _ee
    if _ee is not None:
        return _ee
    try:
        import ee
    except ImportError:
        raise GEEError('Chưa cài thư viện Earth Engine: pip install earthengine-api')
    try:
        key = os.environ.get('GEE_SERVICE_ACCOUNT_KEY')
        if key:
            email = json.load(open(key, encoding='utf-8'))['client_email']
            ee.Initialize(ee.ServiceAccountCredentials(email, key), project=PROJECT_ID)
        else:
            ee.Initialize(project=PROJECT_ID)
    except Exception as e:
        raise GEEError('Chưa kết nối được Google Earth Engine (chưa đăng nhập?). Chạy 1 lần trong PowerShell: '
                       f'earthengine authenticate   - rồi thử lại. Chi tiết: {e}')
    _ee = ee
    return ee


def status():
    """Kiểm tra nhanh kết nối GEE (dùng cho trang quản trị). Trả về (ok, thông báo)."""
    try:
        ee = connect()
        n = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2').limit(1).size().getInfo()
        return True, f'Đã kết nối GEE (dự án {PROJECT_ID})' if n >= 0 else 'Đã kết nối'
    except GEEError as e:
        return False, str(e)
    except Exception as e:
        return False, f'GEE lỗi: {e}'


def month_ready(month, today=None):
    """Tháng đã kết thúc đủ LAG_DAYS ngày chưa (dữ liệu vệ tinh đã đủ trên GEE)."""
    today = today or date.today()
    nxt = date(month.year + month.month // 12, month.month % 12 + 1, 1)
    return today >= nxt + timedelta(days=LAG_DAYS), nxt + timedelta(days=LAG_DAYS)


# ---------------- Xử lý ảnh (giống hệt Colab Cell 1) ----------------
# _setup(): nạp ranh giới TP + lưới ô lên GEE (làm 1 lần)
def _setup():
    if _ctx:
        return _ctx
    ee = connect()
    gaul = ee.FeatureCollection('FAO/GAUL/2015/level1')
    hcm = gaul.filter(ee.Filter.And(ee.Filter.eq('ADM0_NAME', 'Viet Nam'),
                                    ee.Filter.stringContains('ADM1_NAME', 'Ho Chi Minh')))
    _ctx['roi'] = hcm.geometry()
    _ctx['landsat'] = (ee.ImageCollection('LANDSAT/LC08/C02/T1_L2')
                       .merge(ee.ImageCollection('LANDSAT/LC09/C02/T1_L2')).filterBounds(_ctx['roi']))
    cells = pd.read_csv(CELLS_FILE)
    # Như Cell 7: dựng lại ô 1 km từ file đã lưu (tâm ô, đệm 500 m, lấy hình chữ nhật bao)
    _ctx['cells'] = [ee.FeatureCollection([
        ee.Feature(ee.Geometry.Point([r.lon, r.lat]).buffer(500).bounds(),
                   {'cell_id': r.cell_id, 'lon': r.lon, 'lat': r.lat, 'district': r.district})
        for r in part.itertuples()]) for _, part in cells.groupby(np.arange(len(cells)) // CHUNK)]
    _ctx['n_cells'] = len(cells)
    return _ctx


# _prep_landsat(): ảnh Landsat -> LST (°C), NDVI, NDBI; che mây
def _prep_landsat(img):
    ee = _ee
    qa = img.select('QA_PIXEL')
    clear = qa.bitwiseAnd(0b11110).eq(0)               # loại mây, bóng mây, cirrus, dilated cloud
    sr = img.select(['SR_B4', 'SR_B5', 'SR_B6']).multiply(0.0000275).add(-0.2)
    ndvi = sr.normalizedDifference(['SR_B5', 'SR_B4']).rename('NDVI')
    ndbi = sr.normalizedDifference(['SR_B6', 'SR_B5']).rename('NDBI')
    lst = img.select('ST_B10').multiply(0.00341802).add(149.0).subtract(273.15).rename('LST')
    out = ndvi.addBands([ndbi, lst]).updateMask(clear)
    out = out.updateMask(out.select('LST').gt(10).And(out.select('LST').lt(70)))
    return ee.Image(out.copyProperties(img, ['system:time_start']))


# _fill_gaps(): lấp lỗ nhỏ bằng trung bình vùng lân cận
def _fill_gaps(img, radius_m):
    return img.focalMean(radius=radius_m, kernelType='square', units='meters').blend(img)


def _masked(name):
    ee = _ee
    return ee.Image.constant(0).updateMask(ee.Image.constant(0)).rename(name)


# _tvdi(): chỉ số hạn khô TVDI từ quan hệ NDVI - LST
def _tvdi(ndvi, lst, roi):
    ee = _ee
    bins = ndvi.multiply(20).floor().toInt().rename('bin')
    valid = ndvi.gt(0.05).And(ndvi.lt(0.95))
    stack = lst.addBands(bins).updateMask(valid)
    reducer = (ee.Reducer.percentile([2, 98]).combine(ee.Reducer.count(), sharedInputs=True)
               .group(groupField=1, groupName='bin'))
    res = stack.reduceRegion(reducer, roi, 300, maxPixels=1e9).getInfo()
    groups = [g for g in res['groups'] if g['count'] >= 30]
    if len(groups) < 4:
        raise GEEError('không đủ điểm ảnh để fit biên khô/ướt')
    x = np.array([(g['bin'] + 0.5) / 20 for g in groups])
    b, a = np.polyfit(x, np.array([g['p98'] for g in groups]), 1)        # biên khô: hồi quy phân vị 98%
    lst_min = float(np.mean([g['p2'] for g in groups]))                   # biên ướt: trung bình phân vị 2%
    denom = ndvi.multiply(float(b)).add(float(a)).subtract(lst_min).max(1)
    return lst.subtract(lst_min).divide(denom).clamp(0, 1).rename('TVDI')


# _utfvi(): UTFVI = (LST ô - LST TB thành phố) / LST ô
def _utfvi(lst, roi):
    mean_c = lst.reduceRegion(_ee.Reducer.mean(), roi, 300, maxPixels=1e9).get('LST').getInfo()
    mean_k = mean_c + 273.15
    return lst.add(273.15).subtract(mean_k).divide(mean_k).rename('UTFVI')


# _landsat_bands(): ghép các cảnh Landsat trong tháng thành 1 ảnh
def _landsat_bands(col, roi, log):
    lst, ndvi, ndbi = _masked('LST'), _masked('NDVI'), _masked('NDBI')
    tvdi, utfvi = _masked('TVDI'), _masked('UTFVI')
    comp = _fill_gaps(col.map(_prep_landsat).median().clip(roi), 500)
    lst, ndvi, ndbi = comp.select('LST'), comp.select('NDVI'), comp.select('NDBI')
    try:
        tvdi = _tvdi(ndvi, lst, roi)
    except Exception as e:
        log(f'   TVDI lỗi: {e}')
    try:
        utfvi = _utfvi(lst, roi)
    except Exception as e:
        log(f'   UTFVI lỗi: {e}')
    return [lst, ndvi, ndbi, tvdi, utfvi]


# _mean_band(): trung bình tháng của 1 dải ảnh (Sentinel-5P NO2/CO, MODIS AOD...)
def _mean_band(col_id, band, name, k, start, end, roi):
    ee = _ee
    col = ee.ImageCollection(col_id).filterBounds(roi).filterDate(start, end).select(band)
    if col.size().getInfo() == 0:
        return _masked(name), False
    return col.mean().multiply(k).rename(name).clip(roi), True


# _era5(): nhiệt độ không khí, độ ẩm, mưa, gió từ ERA5-Land
def _era5(start, end, roi):
    ee = _ee
    era = ee.ImageCollection('ECMWF/ERA5_LAND/MONTHLY_AGGR').filterDate(start, end)
    if era.size().getInfo() == 0:
        return [_masked(n) for n in ERA5_COLS], False
    e = era.first()
    t = e.select('temperature_2m').subtract(273.15)
    td = e.select('dewpoint_temperature_2m').subtract(273.15)
    rh = ee.Image(1).expression('100*exp(17.625*td/(243.04+td))/exp(17.625*t/(243.04+t))',
                                {'t': t, 'td': td}).rename('RH')
    precip = e.select('total_precipitation_sum').multiply(1000).rename('PRECIP')
    wind = e.select('u_component_of_wind_10m').hypot(e.select('v_component_of_wind_10m')).rename('WIND')
    return [x.clip(roi) for x in (t.rename('T2M'), rh, precip, wind)], True


# Khoảng ngày của tháng / dời tháng
def _month_range(month):
    nxt = date(month.year + month.month // 12, month.month % 12 + 1, 1)
    return f'{month:%Y-%m-%d}', f'{nxt:%Y-%m-%d}'


def _shift(month, k):
    t = month.year * 12 + month.month - 1 + k
    return date(t // 12, t % 12 + 1, 1)


# _reduce_to_cells(): lấy trung bình ảnh theo từng ô lưới 1 km
def _reduce_to_cells(stack, props, cols, log):
    """Lấy trung bình ảnh theo từng ô 1 km (như reduceRegions của Cell 4), từng nhóm 500 ô."""
    ctx = _setup()
    rows = []
    for i, fc in enumerate(ctx['cells']):
        for attempt in range(3):
            try:
                res = stack.reduceRegions(collection=fc, reducer=_ee.Reducer.mean(), scale=100,
                                          crs='EPSG:32648', tileScale=4).getInfo()
                break
            except Exception as e:                        # GEE bận/quá tải: thử lại
                if attempt == 2:
                    raise GEEError(f'GEE lỗi khi tính nhóm ô {i + 1}: {e}')
                log(f'   GEE bận, thử lại nhóm {i + 1}...')
                time.sleep(5 * (attempt + 1))
        for f in res['features']:
            p = f['properties']
            rows.append({'cell_id': p['cell_id'], 'lon': p['lon'], 'lat': p['lat'], 'district': p['district'],
                         **props, **{c: p.get(c) for c in cols}})
        log(f'   đã lấy {len(rows)}/{ctx["n_cells"]} ô')
    return pd.DataFrame(rows)


# ---------------- Hàm chính ----------------
def fetch_month(month, log=print, out_dir=None):
    """Tính dữ liệu 13 băng của 1 tháng trên GEE, ghi data/raw/monthly/GRID_YYYY_MM.csv
    (và WIN_YYYY_MM.csv nếu Landsat thiếu > 20%). out_dir: ghi ra thư mục khác (để kiểm tra). Trả về dict."""
    ee = connect()
    ctx = _setup()
    roi = ctx['roi']
    start, end = _month_range(month)
    t0 = time.time()
    log(f'GEE: tính dữ liệu {month:%m/%Y} (Landsat 8/9, Sentinel-5P, MODIS, ERA5-Land)...')

    n, thr, col = 0, None, None
    for thr in CLOUD_STEPS:                                  # Cell 1: nới ngưỡng mây khi ít cảnh
        col = ctx['landsat'].filterDate(start, end).filter(ee.Filter.lt('CLOUD_COVER', thr))
        n = col.size().getInfo()
        if n >= MIN_SCENES:
            break
    ls = _landsat_bands(col, roi, log) if n > 0 else [_masked(c) for c in LS_COLS]
    log(f'   Landsat: {n} cảnh (mây < {thr}%)')
    no2, ok_no2 = _mean_band('COPERNICUS/S5P/OFFL/L3_NO2', 'tropospheric_NO2_column_number_density', 'NO2', 1e6, start, end, roi)
    co, _ = _mean_band('COPERNICUS/S5P/OFFL/L3_CO', 'CO_column_number_density', 'CO', 1e3, start, end, roi)
    aer, _ = _mean_band('COPERNICUS/S5P/OFFL/L3_AER_AI', 'absorbing_aerosol_index', 'AER_AI', 1, start, end, roi)
    aod, ok_aod = _mean_band('MODIS/061/MCD19A2_GRANULES', 'Optical_Depth_055', 'AOD', 0.001, start, end, roi)
    aod = _fill_gaps(aod, 2000)
    era, ok_era = _era5(start, end, roi)
    log(f'   Sentinel-5P: {"có" if ok_no2 else "CHƯA CÓ"} · MODIS AOD: {"có" if ok_aod else "CHƯA CÓ"} · '
        f'ERA5-Land: {"có" if ok_era else "chưa phát hành (ghi chưa có)"}')
    if not ok_no2 or not ok_aod:
        raise GEEError(f'GEE chưa đủ ảnh Sentinel-5P/MODIS cho {month:%m/%Y}, hãy thử lại sau vài ngày')

    stack = ee.Image.cat(ls + [no2, co, aod, aer] + era).select(COLS).toFloat()
    props = {'year': month.year, 'month': month.month, 'n_landsat': n, 'cloud_thr': thr}
    df = _reduce_to_cells(stack, props, COLS, log)
    if len(df) != ctx['n_cells']:
        raise GEEError(f'Chỉ lấy được {len(df)}/{ctx["n_cells"]} ô')
    out = (out_dir / C.grid_path(month).name) if out_dir else C.grid_path(month)
    out.parent.mkdir(parents=True, exist_ok=True)
    df[['cell_id', 'lon', 'lat', 'district', 'year', 'month', 'n_landsat', 'cloud_thr'] + COLS].to_csv(out, index=False)
    miss = float(df.LST.isna().mean())
    info = {'month': f'{month:%Y-%m}', 'n_landsat': n, 'cloud_thr': thr, 'lst_missing': miss,
            'era5': ok_era, 'file': out.name, 'win_file': None}

    if miss > C.WIN_IF_MISSING:                              # Cell 7: ảnh ghép 3 tháng (tháng trước-tháng sau)
        log(f'   LST thiếu {miss:.0%} > 20% -> tính thêm ảnh ghép 3 tháng')
        w0, w1 = _month_range(_shift(month, -1))[0], _month_range(_shift(month, 1))[1]
        nw, thrw = 0, None
        for thrw in WIN_CLOUD_STEPS:
            colw = ctx['landsat'].filterDate(w0, w1).filter(ee.Filter.lt('CLOUD_COVER', thrw))
            nw = colw.size().getInfo()
            if nw >= WIN_MIN_SCENES:
                break
        if nw > 0:
            wstack = ee.Image.cat(_landsat_bands(colw, roi, log)).select(LS_COLS).toFloat()
            wdf = _reduce_to_cells(wstack, {'year': month.year, 'month': month.month, 'n_win': nw, 'thr_win': thrw},
                                   LS_COLS, log)
            wout = (out_dir / C.win_path(month).name) if out_dir else C.win_path(month)
            wout.parent.mkdir(parents=True, exist_ok=True)
            wdf[['cell_id', 'year', 'month', 'n_win', 'thr_win'] + LS_COLS].to_csv(wout, index=False)
            info['win_file'] = wout.name
            log(f'   ảnh ghép: {nw} cảnh (mây < {thrw}%) -> {wout.name}')
    log(f'GEE xong {month:%m/%Y}: {out.name} ({len(df)} ô, {time.time() - t0:.0f} giây)')
    return info


def fetch_era5(month, log=print):
    """Chỉ lấy 4 băng ERA5-Land của 1 tháng (khi ERA5 phát hành trễ). Trả về đường dẫn file CSV hoặc None."""
    connect()
    ctx = _setup()
    start, end = _month_range(month)
    era, ok = _era5(start, end, ctx['roi'])
    if not ok:
        return None
    stack = _ee.Image.cat(era).select(ERA5_COLS).toFloat()
    df = _reduce_to_cells(stack, {'year': month.year, 'month': month.month}, ERA5_COLS, log)
    out = C.BASE_DIR / 'data' / 'raw' / 'era5' / f'ERA5_{month:%Y_%m}.csv'
    out.parent.mkdir(parents=True, exist_ok=True)
    # Ghi đủ cột bắt buộc của file GRID để dùng lại read_csv; cột Landsat để trống (update_era5 không dùng)
    for c in COLS:
        if c not in df:
            df[c] = np.nan
    df.to_csv(out, index=False)
    return out
