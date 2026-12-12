# ==========================================================================================
# FILE: ingest/forecast_service.py   -   DỰ BÁO CUỐN CHIẾU TRÊN MÁY CHỦ  [SUA-DU-BAO]
# Dùng lại các hàm của pipeline.py. Ai gọi: update_data.py (--train, --forecast, sau mỗi lần nạp tháng)
#   train_models     : huấn luyện 40 mô hình, lưu models/forecast/*.ubj
#   run_forecast     : dự báo từ tháng mới nhất đến mốc cuối, ghi bảng forecast (+ lưu forecast_archive)
#   record_validation: tháng có số thật -> so với dự báo trước 1 tháng -> bảng validation_2026
# ==========================================================================================
# forecast_service.py - dự báo cuốn chiếu trên máy chủ, dùng lại đúng các hàm của pipeline.py (Colab).
#
# Ý tưởng:
#   * Mô hình: mỗi chỉ số x mỗi tầm (1-4 tháng) một mô hình XGBoost, HUẤN LUYỆN MỘT LẦN trên 01/2020-12/2025
#     (giống hệt mô hình giai đoạn F4 đã kiểm định trên 2026). Lưu ra models/forecast/. -> train_models()
#   * Mỗi khi có tháng mới: đặc trưng (trễ 1, trễ 12, trung bình 3 tháng, lân cận, phần lệch...) được tính lại
#     từ dữ liệu MỚI NHẤT trong CSDL, rồi đưa vào mô hình đã lưu -> dự báo 1-4 tháng tiếp theo. -> run_forecast()
#     Từ tháng thứ 5 đến 12/2027: dùng đường cơ sở khí hậu (trung bình cùng tháng 2020-2025), độ tin cậy thấp.
#   * Khi tháng đó có số thật: lấy dự báo trước 1 tháng đã lưu (forecast_archive) so với số thật,
#     ghi vào bảng kiểm định validation_2026. -> record_validation()
# Vì mô hình không huấn luyện lại, mỗi lần cập nhật chỉ mất khoảng 1 phút.
import json
import sys
import time
from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd

from . import config as C
from .clean import utfvi_class

sys.path.insert(0, str(C.BASE_DIR))
import pipeline as pl          # noqa: E402  (file pipeline.py dùng chung với Colab)

# Tên biến trong pipeline -> cột trong bảng observation
# Tên biến trong pipeline -> tên cột trong bảng observation
PIPE_COLS = {v: C.DB_COLS[v] for v in pl.VARS}


class ForecastError(Exception):
    pass


def _log(conn, action, month, status, n, msg, user):
    from .load_month import write_log
    write_log(conn, action, month, status, n, msg, user)


# month_index(): vị trí của 1 tháng trong chuỗi D
def month_index(D, d):
    hit = np.where((D.dates.year == d.year) & (D.dates.month == d.month))[0]
    if not len(hit):
        raise ForecastError(f'CSDL không có tháng {d:%m/%Y}')
    return int(hit[0])


# ---------------- Đọc dữ liệu từ CSDL thành cấu trúc D giống pipeline.load() ----------------
# load_from_db(): đọc toàn bộ observation từ CSDL thành cấu trúc D giống pipeline.load()
def load_from_db(conn):
    cols = ', '.join(f'o.{c}' for c in PIPE_COLS.values())
    with conn.cursor() as cur:
        cur.execute(f'SELECT o.cell_id, o.obs_month, g.lon, g.lat, o.observed, {cols} '
                    f'FROM observation o JOIN grid_cell g USING (cell_id)')
        df = pd.DataFrame(cur.fetchall(), columns=['cell_id', 'date', 'lon', 'lat', 'observed'] + list(PIPE_COLS))
    if df.empty:
        raise ForecastError('Bảng observation trống')
    df['date'] = pd.to_datetime(df.date)
    dates = pd.DatetimeIndex(sorted(df.date.unique()))
    cells = np.sort(df.cell_id.unique())
    T, N = len(dates), len(cells)

    def wide(col):
        return (df.pivot(index='date', columns='cell_id', values=col)
                  .reindex(index=dates, columns=cells).values.astype('float64'))
    OBS = (df.pivot(index='date', columns='cell_id', values='observed')
             .reindex(index=dates, columns=cells).fillna(False).astype(bool).values)
    RAW = {}
    for v in pl.LS:                                  # như pipeline.load: Landsat chỉ giữ ô quan sát thật
        A = wide(v); A[~OBS] = np.nan; RAW[v] = A
    for v in pl.OTHER:
        RAW[v] = wide(v)
    xy = df.drop_duplicates('cell_id').set_index('cell_id').loc[cells, ['lon', 'lat']].values.astype(float)
    mo = dates.month.values
    base_f, BASEST, names = pl.make_features(RAW, mo, xy)
    return SimpleNamespace(d=None, dates=dates, cells=cells, T=T, N=N, mo=mo, RAW=RAW,
                           base=base_f, BASEST=BASEST, xy=xy, names=names)


# ---------------- Huấn luyện 1 lần ----------------
# Đường dẫn file mô hình, vd models/forecast/LST_h1.ubj; models_ready() = đủ 40 file chưa
def model_path(tgt, h):
    return C.FORECAST_MODEL_DIR / f'{tgt}_h{h}.ubj'


def models_ready():
    return all(model_path(t, h).exists() for t in C.FORECAST_TARGETS for h in C.HORIZONS)


def train_models(conn, targets=None, user=None, progress=print):
    """Huấn luyện 40 mô hình trên 01/2020-12/2025 (dừng sớm như fit_xgb của Colab). Chạy 1 lần, vài chục phút."""
    targets = targets or C.FORECAST_TARGETS
    C.FORECAST_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    D = load_from_db(conn)
    tr_end = month_index(D, C.TRAIN_END)
    meta_path = C.FORECAST_MODEL_DIR / 'models_meta.json'
    meta = json.loads(meta_path.read_text(encoding='utf-8')) if meta_path.exists() else {}
    t0 = time.time()
    for tgt in targets:
        for h in C.HORIZONS:
            fd = pl.fold_data(D, tgt, tr_end, [tr_end], h)
            mdl, best = pl.fit_xgb(fd)
            mdl.save_model(model_path(tgt, h))
            meta.setdefault(tgt, {})[str(h)] = {'trees': best, 'train_rows': int(len(fd.ya))}
            progress(f'  {tgt} trước {h} tháng: {best} cây, {len(fd.ya):,} dòng huấn luyện ({time.time() - t0:.0f} s)')
    meta['_info'] = {'train_end': f'{C.TRAIN_END:%Y-%m}', 'xgboost': pl.xgb.__version__,
                     'features': list(D.names) + ['LST_cellmean', 'NDVI_cellmean', 'NDBI_cellmean',
                                                  'clim', 'anom1', 'anom3'],
                     'trained_at': time.strftime('%Y-%m-%d %H:%M')}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    _log(conn, 'train', C.TRAIN_END, 'ok', None, f'Huấn luyện {len(targets)} chỉ số x {len(C.HORIZONS)} tầm, '
         f'{time.time() - t0:.0f} giây', user)


# load_model(): đọc 1 mô hình XGBoost đã lưu
def load_model(tgt, h):
    m = pl.xgb.XGBRegressor()
    m.load_model(model_path(tgt, h))
    return m


# ---------------- Dự báo cuốn chiếu ----------------
# _reliability(): đọc bảng reliability (khoảng sai số theo tầm)
def _reliability(conn):
    with conn.cursor() as cur:
        cur.execute('SELECT indicator, horizon, err_q10, err_q90 FROM reliability')
        return {(i, h): (q10, q90) for i, h, q10, q90 in cur.fetchall()}


def _origin(D, tgt):
    """Tháng gốc của dự báo = tháng mới nhất chỉ số này có dữ liệu (ERA5 có thể trễ hơn Landsat).
    Chỉ số Landsat luôn dùng tháng mới nhất (tháng mây nhiều thì mô hình dùng giá trị điền tiếp, như kiểm thử)."""
    if tgt in pl.LS:
        return D.T - 1
    ok = np.where(np.isfinite(D.RAW[tgt]).any(axis=1))[0]
    return int(ok[-1])


MAX_AHEAD = 60          # dự báo xa nhất 60 tháng sau tháng dữ liệu cuối (tránh bảng quá lớn)


def stored_end(conn):
    """Mốc 'dự báo đến tháng' admin đã chọn (lưu trong app_meta); chưa chọn thì dùng FORECAST_END."""
    with conn.cursor() as cur:
        cur.execute("SELECT value->>'forecast_end' FROM app_meta WHERE key = 'meta'")
        row = cur.fetchone()
    if row and row[0]:
        y, m = map(int, row[0].split('-'))
        return date(y, m, 1)
    return C.FORECAST_END


def stored_targets(conn):
    """Các chỉ số admin chọn dự báo (lưu trong app_meta). None = tất cả."""
    with conn.cursor() as cur:
        cur.execute("SELECT value->'forecast_targets' FROM app_meta WHERE key = 'meta'")
        row = cur.fetchone()
    v = row[0] if row else None
    if isinstance(v, str):
        v = json.loads(v)
    v = [t for t in (v or []) if t in C.FORECAST_TARGETS]
    return v or None


def predict_all(conn, D=None, end=None, targets=None):
    """Trả về DataFrame dự báo cho các chỉ số `targets` (mặc định: tất cả), từ tháng sau tháng gốc đến `end`.
    Tầm 1-4 tháng: XGBoost; từ tháng thứ 5: đường cơ sở khí hậu."""
    if not models_ready():
        raise ForecastError('Chưa có mô hình. Chạy 1 lần: python manage.py update_data --train')
    targets = [t for t in (targets or C.FORECAST_TARGETS) if t in C.FORECAST_TARGETS]
    if not targets:
        raise ForecastError('Không có chỉ số hợp lệ để dự báo')
    D = D or load_from_db(conn)
    tr_end = month_index(D, C.TRAIN_END)
    last = D.dates[-1]
    end = pd.Timestamp(end or stored_end(conn))
    end = max(end, last + pd.offsets.MonthBegin(max(C.HORIZONS)))     # ít nhất 4 tháng
    end = min(end, last + pd.offsets.MonthBegin(MAX_AHEAD))
    k = (end.year - last.year) * 12 + end.month - last.month
    D1 = pl.extend(D, k)
    rel = _reliability(conn)
    out = []
    for tgt in targets:
        O = _origin(D, tgt)
        CL = None
        for h in C.HORIZONS:
            t = O + h
            ST, CLh, _ = pl.build_fold(D1, tgt, tr_end, h)
            CL = CLh if CL is None else CL
            pred = load_model(tgt, h).predict(ST[:, t, :].T) + CLh[t]
            out.append((tgt, O, t, h, pred, CLh[t], 'xgb', rel.get((tgt, h))))
        for t in range(O + max(C.HORIZONS) + 1, D1.T):           # tầm xa: đường cơ sở khí hậu
            out.append((tgt, O, t, t - O, CL[t].copy(), CL[t], 'climatology', rel.get((tgt, max(C.HORIZONS)))))
    frames = []
    for tgt, O, t, h, pred, clim, method, q in out:
        q10, q90 = q if q else (np.nan, np.nan)
        lo, hi = pred + q10, pred + q90
        if tgt in C.CLIP:
            a, b = C.CLIP[tgt]
            pred, lo, hi = np.clip(pred, a, b), np.clip(lo, a, b), np.clip(hi, a, b)
        f = pd.DataFrame({'cell_id': D.cells, 'indicator': tgt, 'target_month': D1.dates[t].date(),
                          'horizon': h, 'forecast': pred, 'lower': lo, 'upper': hi, 'climatology': clim,
                          'method': method, 'issued_month': D.dates[O].date()})
        f['utfvi_class'] = pd.array(utfvi_class(pred), dtype='Int64') if tgt == 'UTFVI' else pd.NA
        frames.append(f)
    return pd.concat(frames, ignore_index=True)


FC_COLS = ['cell_id', 'indicator', 'target_month', 'horizon', 'forecast', 'lower', 'upper', 'climatology',
           'utfvi_class', 'method', 'issued_month']


def run_forecast(conn, user=None, end=None, targets=None):
    """Dự báo lại từ dữ liệu mới nhất, lưu bản sao tầm 1-4 vào forecast_archive.
    `end` (date) và `targets` (chỉ số được chọn) được ghi nhớ cho các lần cập nhật sau.
    targets truyền vào = admin vừa chọn ở trang "Dự báo theo yêu cầu"; không truyền (sau khi nạp tháng mới,
    đưa về 12/2025...) -> dùng lại lựa chọn đã nhớ. Chỉ số KHÔNG được chọn thì không có dự báo trên WebGIS."""
    from .load_month import _copy, ensure_schema, refresh_meta
    t0 = time.time()
    try:
        chosen = sorted(set(targets)) if targets else stored_targets(conn)
        fc = predict_all(conn, end=end, targets=chosen)
        inds = sorted(fc.indicator.unique())
        with conn.cursor() as cur:
            ensure_schema(cur)
            cur.execute('DELETE FROM forecast')          # gỡ cả dự báo của chỉ số không còn được chọn
            _copy(cur, fc, 'forecast', FC_COLS)
            arc = fc[fc.method == 'xgb']
            cur.execute('CREATE TEMP TABLE stg_fca (LIKE forecast_archive INCLUDING DEFAULTS) ON COMMIT DROP')
            cols = ['issued_month', 'cell_id', 'indicator', 'target_month', 'horizon', 'forecast', 'lower', 'upper',
                    'climatology']
            _copy(cur, arc, 'stg_fca', cols)
            cur.execute(f"""INSERT INTO forecast_archive ({','.join(cols)}) SELECT {','.join(cols)} FROM stg_fca
                            ON CONFLICT (issued_month, indicator, target_month, cell_id) DO UPDATE SET
                              horizon = EXCLUDED.horizon, forecast = EXCLUDED.forecast, lower = EXCLUDED.lower,
                              upper = EXCLUDED.upper, climatology = EXCLUDED.climatology, created_at = now()""")
            meta = refresh_meta(cur)
            issued = {i: f'{d:%Y-%m}' for i, d in fc.groupby('indicator').issued_month.first().items()}
            cur.execute('SELECT max(target_month) FROM forecast')
            until = cur.fetchone()[0]
            meta.update({'forecast_until': f'{until:%Y-%m}', 'forecast_issued': issued,
                         'forecast_model_horizon': max(C.HORIZONS)})
            if end is not None:
                meta['forecast_end'] = f'{end:%Y-%m}'
            if targets:
                meta['forecast_targets'] = None if set(inds) == set(C.FORECAST_TARGETS) else inds
            cur.execute("UPDATE app_meta SET value = %s WHERE key = 'meta'", (json.dumps(meta, ensure_ascii=False),))
        conn.commit()
    except Exception as e:
        conn.rollback()
        _log(conn, 'forecast', None, 'error', None, f'{type(e).__name__}: {e}', user)
        raise
    months = sorted(fc.target_month.unique())
    off = [t for t in C.FORECAST_TARGETS if t not in inds]
    msg = (f'Dự báo {months[0]:%m/%Y}-{months[-1]:%m/%Y} cho {len(inds)} chỉ số ({", ".join(inds)}; '
           f'{len(fc):,} dòng, {time.time() - t0:.0f} giây)' + (f'. Không dự báo: {", ".join(off)}' if off else ''))
    _log(conn, 'forecast', months[0], 'ok', len(fc), msg, user)
    return len(fc), msg


def record_validation(conn, month, user=None):
    """Tháng `month` vừa có số thật: ghép với dự báo trước 1 tháng đã lưu -> bảng kiểm định."""
    month = month if isinstance(month, date) else pd.Timestamp(month).date()
    parts = []
    for tgt in C.FORECAST_TARGETS:
        col = C.DB_COLS[tgt]
        only_obs = 'AND o.observed' if tgt in pl.LS else ''        # như kiểm thử: chỉ ô quan sát thật
        parts.append(f"""SELECT a.cell_id, a.indicator, a.target_month, o.{col}, a.forecast, a.climatology
                         FROM forecast_archive a JOIN observation o
                           ON o.cell_id = a.cell_id AND o.obs_month = a.target_month
                         WHERE a.indicator = '{tgt}' AND a.target_month = %(m)s AND a.horizon = 1
                           AND o.{col} IS NOT NULL {only_obs}""")
    sql = f"""INSERT INTO validation_2026 (cell_id, indicator, obs_month, actual, forecast, climatology)
              {' UNION ALL '.join(parts)}
              ON CONFLICT (cell_id, indicator, obs_month) DO UPDATE SET actual = EXCLUDED.actual,
                  forecast = EXCLUDED.forecast, climatology = EXCLUDED.climatology"""
    with conn.cursor() as cur:
        cur.execute(sql, {'m': month})
        n = cur.rowcount
    conn.commit()
    if n:
        _log(conn, 'validation', month, 'ok', n, f'{month:%m/%Y}: ghép {n:,} cặp dự báo - thực tế', user)
    return n
