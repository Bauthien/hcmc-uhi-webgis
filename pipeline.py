# ==========================================================================================
# FILE: pipeline.py   -   MÔ HÌNH DỰ BÁO XGBoost (dùng CHUNG cho Colab và máy chủ)
# Ai dùng: ingest/forecast_service.py (máy chủ) và các notebook Colab (import pipeline as pl).
# Ý TƯỞNG: mỗi chỉ số x mỗi tầm (1-4 tháng) = 1 mô hình. Mô hình KHÔNG dự báo thẳng giá trị mà dự báo
# "phần lệch so với khí hậu" (anomaly); giá trị dự báo = khí hậu cùng tháng + phần lệch dự báo.
# MỤC LỤC: shift, nmean (tiện ích) -> load (đọc dữ liệu) -> make_features (tạo đặc trưng) -> extend (thêm tháng tương lai)
#          -> make_folds (4 giai đoạn kiểm thử) -> build_fold/fold_data (tạo bảng huấn luyện) -> fit_xgb (huấn luyện)
#          -> rmse_vs_clim (đánh giá so với khí hậu)
# ==========================================================================================
# pipeline.py - dùng chung cho các notebook (bản 2: có dự báo nhiều tháng)
import warnings
import numpy as np, pandas as pd
import xgboost as xgb
from types import SimpleNamespace
from scipy.spatial import cKDTree

import os
# Trên Colab: thư mục Google Drive; trên máy chủ: đặt biến môi trường UHI_BASE (mặc định: thư mục chứa file này)
BASE = os.environ.get('UHI_BASE', '/content/drive/MyDrive/DACN_HCM_Environment' if os.path.exists('/content/drive') else os.path.dirname(os.path.abspath(__file__)))
# [SUA-CHI-SO] LS = 5 chỉ số Landsat; OTHER = biến khác (một số chỉ là đặc trưng phụ, không hiện trên web)
LS = ['LST', 'NDVI', 'NDBI', 'TVDI', 'UTFVI']
OTHER = ['NO2', 'CO', 'AOD', 'AER_AI', 'T2M', 'RH', 'PRECIP', 'WIND']
VARS = LS + OTHER
# Tham số XGBoost mặc định: tốc độ học 0,05, độ sâu cây 7, lấy mẫu 80% dòng/cột... (random_state cố định để chạy lại ra cùng kết quả)
XGB_DEFAULT = dict(learning_rate=0.05, max_depth=7, subsample=0.8, colsample_bytree=0.8,
                   min_child_weight=5, tree_method='hist', n_jobs=-1, random_state=42, base_score=0.0)


# shift(A, k): dời mảng theo thời gian k tháng (giá trị tháng t-k đặt vào tháng t); k tháng đầu = NaN
def shift(A, k):
    out = np.full_like(A, np.nan, dtype='float64'); out[k:] = A[:-k]; return out


# nmean(): trung bình bỏ qua NaN của nhiều mảng (tắt cảnh báo khi toàn NaN)
def nmean(arrs):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        return np.nanmean(np.stack(arrs), axis=0)


# load(): đọc dataset_monthly_final.csv -> cấu trúc D (ma trận [tháng x ô] cho từng biến + đặc trưng)
def load(base=BASE):
    d = pd.read_csv(f'{base}/data/processed/dataset_monthly_final.csv', parse_dates=['date'])
    need = ['LS_observed', 'split', 'lon', 'lat'] + [v + '_raw' for v in LS]
    miss = [c for c in need if c not in d.columns]
    assert not miss, f'File final thiếu cột {miss}'
    # Bỏ các tháng bị loại (ảnh lỗi)
    d = d[d.split != 'excluded']
    dates = pd.DatetimeIndex(sorted(d.date.unique()))
    cells = np.sort(d.cell_id.unique())
    T, N = len(dates), len(cells)
    mo = dates.month.values

    # wide(col): bảng dài -> ma trận [tháng x ô]
    def wide(col):
        return (d.pivot(index='date', columns='cell_id', values=col)
                  .reindex(index=dates, columns=cells).values.astype('float64'))
    # OBS: ô-tháng có quan sát Landsat thật (không nội suy)
    OBS = (d.pivot(index='date', columns='cell_id', values='LS_observed')
             .reindex(index=dates, columns=cells).fillna(False).astype(bool).values)
    RAW = {}
    # Chỉ số Landsat: chỉ giữ giá trị quan sát thật, còn lại để NaN
    for v in LS:
        A = wide(v + '_raw'); A[~OBS] = np.nan; RAW[v] = A
    for v in OTHER:
        RAW[v] = wide(v)

    # Tọa độ (kinh độ, vĩ độ) của từng ô
    xy = d.drop_duplicates('cell_id').set_index('cell_id').loc[cells, ['lon', 'lat']].values
    base_f, BASEST, names = make_features(RAW, mo, xy)
    return SimpleNamespace(d=d, dates=dates, cells=cells, T=T, N=N, mo=mo, RAW=RAW,
                           base=base_f, BASEST=BASEST, xy=xy, names=names)


# make_features(): tạo ĐẶC TRƯNG cho mô hình từ dữ liệu quá khứ
def make_features(RAW, mo, xy):
    T, N = len(mo), xy.shape[0]
    # Landsat: điền tiếp giá trị gần nhất (chỉ dùng quá khứ)
    SER = {v: (pd.DataFrame(RAW[v]).ffill().values if v in LS else RAW[v]) for v in VARS}
    base_f = {}
    for v in VARS:
        # Với mỗi biến: giá trị tháng trước (lag1), cùng tháng năm trước (lag12), trung bình 3 tháng trước (roll3)
        base_f[f'{v}_lag1'] = shift(SER[v], 1)
        base_f[f'{v}_lag12'] = shift(SER[v], 12)
        base_f[f'{v}_roll3'] = nmean([shift(SER[v], 1), shift(SER[v], 2), shift(SER[v], 3)])
    # 8 ô lân cận gần nhất (cKDTree) -> trung bình tháng trước của ô lân cận cho LST, NDVI, NDBI
    _, nb = cKDTree(xy).query(xy, k=9); nb = nb[:, 1:]
    for v in ['LST', 'NDVI', 'NDBI']:
        base_f[f'{v}_nb_lag1'] = nmean([base_f[f'{v}_lag1'][:, nb[:, j]] for j in range(8)])
    # Vị trí (kinh độ, vĩ độ) và mùa (sin/cos của tháng, để tháng 12 'gần' tháng 1)
    base_f['lon'] = np.broadcast_to(xy[:, 0], (T, N)).copy()
    base_f['lat'] = np.broadcast_to(xy[:, 1], (T, N)).copy()
    base_f['m_sin'] = np.broadcast_to(np.sin(2 * np.pi * mo / 12)[:, None], (T, N)).copy()
    base_f['m_cos'] = np.broadcast_to(np.cos(2 * np.pi * mo / 12)[:, None], (T, N)).copy()
    # Gom thành mảng 3 chiều [đặc trưng x tháng x ô]
    names = list(base_f)
    BASEST = np.stack([base_f[k] for k in names]).astype('float32')
    return base_f, BASEST, names


def extend(D, k):
    """Thêm k tháng tương lai (dữ liệu trống) vào cuối chuỗi, để dự báo."""
    new_dates = D.dates.append(pd.date_range(D.dates[-1] + pd.offsets.MonthBegin(1), periods=k, freq='MS'))
    RAW = {v: np.vstack([A, np.full((k, D.N), np.nan)]) for v, A in D.RAW.items()}
    mo = new_dates.month.values
    base_f, BASEST, names = make_features(RAW, mo, D.xy)
    return SimpleNamespace(d=D.d, dates=new_dates, cells=D.cells, T=D.T + k, N=D.N, mo=mo, RAW=RAW,
                           base=base_f, BASEST=BASEST, xy=D.xy, names=names)


# Vị trí (chỉ số) của tháng y-m trong chuỗi
def month_idx(D, y, m):
    return int(np.where((D.dates.year == y) & (D.dates.month == m))[0][0])


# 4 giai đoạn kiểm thử (walk-forward): huấn luyện đến cuối năm trước, kiểm thử năm sau
def make_folds(D):
    i = lambda y, m: month_idx(D, y, m)
    return [
        ('F1: kiểm thử 2023',         i(2022, 12), list(range(i(2023, 1), i(2023, 12) + 1))),
        ('F2: kiểm thử 2024',         i(2023, 12), list(range(i(2024, 1), i(2024, 12) + 1))),
        ('F3: kiểm thử 2025',         i(2024, 12), list(range(i(2025, 1), i(2025, 12) + 1))),
        ('F4: kiểm thử 2026 (T1-T8)', i(2025, 12), list(range(i(2026, 1), i(2026, 8) + 1))),
    ]


# build_fold(): tính KHÍ HẬU (TB cùng tháng dương lịch trong tập huấn luyện) + đặc trưng phần lệch
def build_fold(D, tgt, tr_end, h=1):
    T, N, mo, RAW = D.T, D.N, D.mo, D.RAW
    Y = RAW[tgt]
    # CL = khí hậu từng ô-tháng. Trong tập huấn luyện bỏ chính năm đó ra khi tính (tránh rò rỉ thông tin)
    CL = np.full((T, N), np.nan)
    for m in range(1, 13):
        tm = np.array([t for t in range(tr_end + 1) if mo[t] == m])
        if len(tm) == 0: continue
        Ym = Y[tm]
        s = np.nansum(Ym, axis=0); c = (~np.isnan(Ym)).sum(axis=0)
        with np.errstate(divide='ignore', invalid='ignore'):
            full = np.where(c > 0, s / c, np.nan)
            for j, t in enumerate(tm):
                cc = c - (~np.isnan(Ym[j])); ss = s - np.nan_to_num(Ym[j])
                CL[t] = np.where(cc > 0, ss / cc, np.nan)
        for t in range(tr_end + 1, T):
            if mo[t] == m: CL[t] = full
    # Ô chưa có khí hậu -> dùng trung bình chung của ô
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        cm = np.nanmean(Y[:tr_end + 1], axis=0)
    CL = np.where(np.isnan(CL), cm[None, :], CL)
    # AN = phần lệch so với khí hậu; anom1 = lệch tháng trước; anom3 = lệch TB 3 tháng trước
    AN = pd.DataFrame(Y - CL).ffill(limit=3).values
    anom1 = shift(AN, 1)
    anom3 = nmean([shift(AN, 1), shift(AN, 2), shift(AN, 3)])
    # Trung bình dài hạn của từng ô (LST, NDVI, NDBI) làm đặc trưng tĩnh
    cmean = []
    for v in ['LST', 'NDVI', 'NDBI']:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            cmean.append(np.broadcast_to(np.nanmean(RAW[v][:tr_end + 1], axis=0), (T, N)))
    # Ghép đặc trưng cơ bản + đặc trưng riêng của chỉ số đang dự báo
    extra = np.stack(cmean + [CL, anom1, anom3]).astype('float32')
    ST = np.concatenate([D.BASEST, extra], axis=0)
    names = list(D.names) + ['LST_cellmean', 'NDVI_cellmean', 'NDBI_cellmean', 'clim', 'anom1', 'anom3']
    if h > 1:        # dự báo trước h tháng: các biến "tháng trước" lùi thêm h-1 tháng
        for i, nm in enumerate(names):
            if nm.endswith(('_lag1', '_roll3')) or nm in ('anom1', 'anom3'):
                ST[i] = shift(ST[i].astype('float64'), h - 1).astype('float32')
    return ST, CL, Y


def fold_data(D, tgt, tr_end, test_idx, h=1):
    """Dữ liệu huấn luyện/kiểm thử cho 1 chỉ số và 1 giai đoạn (dự báo phần lệch so với khí hậu)."""
    ST, CL, Y = build_fold(D, tgt, tr_end, h)
    F, N = ST.shape[0], D.N
    def rows(ix):
        return ST[:, ix, :].reshape(F, -1).T, Y[ix].reshape(-1), CL[ix].reshape(-1), np.repeat(ix, N)
    Xtr, ytr, cltr, ttr = rows(np.arange(12, tr_end + 1))
    ok = np.isfinite(ytr) & np.isfinite(cltr)
    Xte, yte, clte, tte = rows(np.array(test_idx))
    return SimpleNamespace(Xtr=Xtr[ok], ya=(ytr - cltr)[ok], ttr=ttr[ok], tr_end=tr_end,
                           Xte=Xte, yte=yte, clte=clte, tte=tte)


# fit_xgb(): huấn luyện 2 bước - (1) giữ 6 tháng cuối làm tập kiểm tra để tìm số cây tốt nhất (dừng sớm),
# (2) huấn luyện lại trên toàn bộ với đúng số cây đó. Trả về (mô hình, số cây)
def fit_xgb(fd, params=None):
    p = dict(XGB_DEFAULT); p.update(params or {})
    va = fd.ttr > fd.tr_end - 6
    m1 = xgb.XGBRegressor(n_estimators=1500, early_stopping_rounds=50, **p)
    m1.fit(fd.Xtr[~va], fd.ya[~va], eval_set=[(fd.Xtr[va], fd.ya[va])], verbose=False)
    best = int(m1.best_iteration) + 1
    return xgb.XGBRegressor(n_estimators=best, **p).fit(fd.Xtr, fd.ya), best


# rmse_vs_clim(): RMSE của mô hình và của khí hậu trên tập kiểm thử (mô hình < khí hậu = có ích)
def rmse_vs_clim(fd, model):
    pred = model.predict(fd.Xte) + fd.clte
    good = np.isfinite(fd.yte) & np.isfinite(pred) & np.isfinite(fd.clte)
    y = fd.yte[good]
    r_m = float(np.sqrt(np.mean((pred[good] - y) ** 2)))
    r_c = float(np.sqrt(np.mean((fd.clte[good] - y) ** 2)))
    return r_m, r_c