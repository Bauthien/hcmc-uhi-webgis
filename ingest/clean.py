# ==========================================================================================
# FILE: ingest/clean.py   -   LÀM SẠCH DỮ LIỆU 1 THÁNG  [SUA-LAM-SACH]
# Hàm chính clean_month(); các ngưỡng nằm ở ingest/config.py. Ai gọi: ingest/load_month.py
# ==========================================================================================
# clean.py - làm sạch dữ liệu 1 tháng theo đúng quy tắc đã dùng cho 2020-2025.
# Hàm chính: clean_month(). Hàm này KHÔNG đụng tới CSDL: nhận bảng thô + giá trị tháng trước,
# trả về bảng sạch đúng cột của bảng observation, nên kiểm thử được độc lập.
#
# Các bước (theo BAN_GIAO mục 5):
#   1. Kiểm tra file: đủ cột, đủ 1.981 ô, đúng tháng.
#   2. Chọn ảnh Landsat: thiếu LST > 20% số ô -> dùng ảnh ghép 3 tháng (WIN).
#   3. Loại tháng (bad) nếu vẫn thiếu > 50%, hoặc (LST - T2M) lệch > 3 độ lệch chuẩn robust so với
#      cùng tháng các năm 2020-2025 (Colab cell 9), hoặc admin chủ động đánh dấu.
#   4. Loại giá trị ngoài khoảng (LST 20-55 °C, NDVI -0,6..0,95) và ngoại lai > 4 x MAD theo ô
#      (MAD tối thiểu LST 1 °C, NDVI 0,03; Colab cell 11).
#   5. Ô không có quan sát thật: Landsat, NO2, CO lấy giá trị tháng trước của chính ô đó (điền tiếp,
#      giống tập kiểm thử: chỉ dùng quá khứ). AOD, T2M, mưa lấy ô gần nhất cùng tháng.
#   6. ERA5-Land chưa phát hành (T2M, mưa trống toàn bộ) -> để trống, ghi "chưa có", không chặn việc nạp.
#   7. Tính mức UTFVI 1..6.
import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config as C


class CleanError(Exception):
    """Lỗi dữ liệu đầu vào: thông báo bằng tiếng Việt để hiển thị thẳng cho admin."""


# CleanReport: kết quả làm sạch (nguồn ảnh, tỉ lệ thiếu, số ô thật, số ô ngoại lai, cảnh báo) - in ra cho admin xem
@dataclass
class CleanReport:
    month: str
    ls_source: str = 'month'
    landsat_missing: float = 0.0
    n_observed: int = 0
    n_outlier: int = 0
    era5_available: bool = True
    era5_z: float | None = None
    filled: dict = field(default_factory=dict)      # số ô được điền theo từng biến
    warnings: list = field(default_factory=list)

    def summary(self):
        src = {'month': 'ảnh trong tháng', 'win3': 'ảnh ghép 3 tháng', 'bad': 'THÁNG BỊ LOẠI (không dùng Landsat)'}
        s = (f'{self.month}: Landsat = {src[self.ls_source]}, thiếu {self.landsat_missing:.1%}, '
             f'{self.n_observed} ô quan sát thật, {self.n_outlier} ô ngoại lai; '
             f'ERA5-Land: {"có" if self.era5_available else "CHƯA CÓ"}')
        if self.warnings:
            s += ' | Cảnh báo: ' + '; '.join(self.warnings)
        return s


# load_stats(): đọc thống kê làm sạch 'đóng băng' từ 2020-2025 (models/clean_stats_*.csv/json)
def load_stats():
    if not C.CLEAN_STATS_CELL.exists():
        raise CleanError(f'Chưa có {C.CLEAN_STATS_CELL.name}. Chạy 1 lần: python -m ingest.build_clean_stats')
    cell = pd.read_csv(C.CLEAN_STATS_CELL).set_index('cell_id')
    month = json.loads(C.CLEAN_STATS_MONTH.read_text(encoding='utf-8'))
    return cell, month


def read_csv(path_or_file, month, kind='GRID'):
    """Đọc file GRID/WIN, kiểm tra cột và tháng. path_or_file có thể là đường dẫn hoặc file tải lên."""
    try:
        df = pd.read_csv(path_or_file, encoding='utf-8-sig')
    except Exception as e:
        raise CleanError(f'Không đọc được file {kind}: {e}')
    need = C.REQUIRED_COLS if kind == 'GRID' else ['cell_id'] + C.LANDSAT
    miss = [c for c in need if c not in df.columns]
    if miss:
        raise CleanError(f'File {kind} thiếu cột: {", ".join(miss)}')
    if {'year', 'month'} <= set(df.columns):
        ym = set(zip(df.year.astype(int), df.month.astype(int)))
        if ym != {(month.year, month.month)}:
            raise CleanError(f'File {kind} ghi tháng {sorted(ym)} nhưng đang nạp {month:%m/%Y}')
    if kind == 'GRID':                       # biến phụ cho mô hình: file thủ công có thể không có
        for c in C.EXTRA_VARS:
            if c not in df.columns:
                df[c] = np.nan
        need = need + C.EXTRA_VARS
    for c in need[1:]:
        df[c] = pd.to_numeric(df[c], errors='coerce')
    if df.cell_id.duplicated().any():
        raise CleanError(f'File {kind} có cell_id trùng lặp')
    return df


def _nearest_fill(values, lon, lat):
    """Ô thiếu lấy giá trị của ô có dữ liệu gần nhất (khoảng cách theo độ, như trên Colab)."""
    v = values.copy()
    miss = np.isnan(v)
    if not miss.any() or miss.all():          # đủ dữ liệu, hoặc trống toàn bộ (để bên gọi xử lý)
        return v, 0
    ok = np.flatnonzero(~miss)
    for i in np.flatnonzero(miss):
        j = ok[np.argmin((lon[ok] - lon[i]) ** 2 + (lat[ok] - lat[i]) ** 2)]
        v[i] = v[j]
    return v, int(miss.sum())


# utfvi_class(): đổi giá trị UTFVI thành mức 1..6 theo C.UTFVI_THRESHOLDS
def utfvi_class(u):
    k = np.where(np.isnan(u), np.nan, 1.0)
    for t in C.UTFVI_THRESHOLDS:
        k = np.where(u > t, k + 1, k)
    return k


def clean_month(month, grid, cells, prev, win=None, force_source=None, stats=None):
    """
    month: date ngày 1 của tháng cần nạp.
    grid:  DataFrame đọc từ GRID_YYYY_MM.csv (read_csv).
    cells: DataFrame cell_id, lon, lat của 1.981 ô (lấy từ bảng grid_cell).
    prev:  DataFrame giá trị đã làm sạch của tháng liền trước, index cell_id, cột LANDSAT + NO2, CO, AOD.
    win:   DataFrame ảnh ghép 3 tháng (tùy chọn).
    force_source: None | 'month' | 'win3' | 'bad' -> admin chọn tay nguồn Landsat.
    Trả về (DataFrame đúng cột bảng observation, CleanReport).
    """
    cell_stats, month_stats = stats or load_stats()
    rep = CleanReport(month=f'{month:%Y-%m}')
    ids = cells.cell_id.values
    lon, lat = cells.lon.values.astype(float), cells.lat.values.astype(float)

    # 1. Chỉ giữ 1.981 ô của lưới (file GEE có thêm 1 ô "Unknown" ngoài ranh giới)
    g = grid.set_index('cell_id').reindex(ids)
    n_absent = int(g[C.LANDSAT + C.FFILL_VARS + C.NEAREST_VARS].isna().all(axis=1).sum())
    if n_absent > 0.05 * len(ids):
        raise CleanError(f'File thiếu {n_absent}/{len(ids)} ô lưới, kiểm tra lại file có đúng lưới 1 km không')
    missing = prev.index.symmetric_difference(pd.Index(ids))
    if len(missing):
        raise CleanError(f'Tháng trước trong CSDL không khớp lưới ({len(missing)} ô lệch)')
    prev = prev.reindex(ids)

    # 2. Chọn ảnh Landsat
    ls = g[C.LANDSAT].copy()
    rep.landsat_missing = float(ls.LST.isna().mean())
    if force_source in ('win3', None) and (force_source == 'win3' or rep.landsat_missing > C.WIN_IF_MISSING):
        if win is not None:
            ls = win.set_index('cell_id').reindex(ids)[C.LANDSAT]
            rep.ls_source = 'win3'
            rep.landsat_missing = float(ls.LST.isna().mean())
        elif force_source == 'win3':
            raise CleanError('Đã chọn ảnh ghép 3 tháng nhưng không có file WIN')
        else:
            rep.warnings.append(f'thiếu LST {rep.landsat_missing:.0%} > 20% nhưng không có file WIN_{month:%Y_%m}.csv')

    # 3. Kiểm tra tháng bất thường
    era5_all_missing = g[C.ERA5_VARS].isna().all().all()
    rep.era5_available = not era5_all_missing
    valid = np.ones(len(ids), bool)
    for k, (lo, hi) in C.VALID_RANGE.items():
        valid &= ls[k].between(lo, hi).values
    if rep.era5_available and ls.LST.notna().any():
        # Cell 9: chênh = LST TB - T2M TB, so với trung vị chênh của cùng tháng dương lịch 2020-2025
        chenh = float(np.nanmean(ls.LST.values) - np.nanmean(g.T2M.values))
        lech = chenh - month_stats['chenh_clim'][str(month.month)]
        rep.era5_z = (lech - month_stats['lech_median']) / month_stats['lech_robust_sd']
    if force_source == 'bad':
        rep.ls_source = 'bad'
        rep.warnings.append('admin đánh dấu tháng bị loại')
    elif force_source is None and rep.landsat_missing > C.BAD_IF_MISSING:
        rep.ls_source = 'bad'
        rep.warnings.append(f'thiếu LST {rep.landsat_missing:.0%} > 50% -> loại tháng')
    elif force_source is None and rep.era5_z is not None and abs(rep.era5_z) > C.BAD_ERA5_Z:
        rep.ls_source = 'bad'
        rep.warnings.append(f'LST - T2M lệch {rep.era5_z:+.1f} độ lệch chuẩn so với cùng tháng các năm -> loại tháng')
    elif force_source is None and rep.era5_z is None:
        rep.warnings.append('không kiểm tra được độ lệch so với ERA5 (ERA5 chưa có)')

    # 4. Ngoài khoảng + ngoại lai theo ô (thống kê đóng băng 2020-2025)
    has_raw = ls.LST.notna().values
    outlier = has_raw & ~valid
    st = cell_stats.reindex(ids)
    for k in C.OUTLIER_VARS:
        x = np.where(valid, ls[k].values, np.nan)
        anom = x - np.nanmedian(x) if valid.any() else x
        dev = np.abs(anom - st[f'{k.lower()}_med'].values)
        outlier |= valid & (dev > C.OUTLIER_K * st[f'{k.lower()}_mad'].values)
    observed = has_raw & ~outlier & (rep.ls_source != 'bad')
    if rep.ls_source != 'bad':
        rep.n_outlier = int(outlier.sum())
    rep.n_observed = int(observed.sum())

    out = pd.DataFrame({'cell_id': ids})
    # 5a. Landsat: ô không quan sát thật -> giá trị tháng trước của chính ô (điền tiếp)
    for k in C.LANDSAT:
        v = np.where(observed, ls[k].values, prev[k].values)
        out[k] = v
        rep.filled[k] = int((~observed).sum())
    # 5b. NO2, CO, AER_AI: điền tiếp theo ô
    for k in C.FFILL_VARS:
        v = g[k].values.astype(float)
        miss = np.isnan(v)
        out[k] = np.where(miss, prev[k].values if k in prev else np.nan, v)
        rep.filled[k] = int(miss.sum())
    # 5c. AOD, T2M, mưa, RH, gió: ô gần nhất cùng tháng
    for k in C.NEAREST_VARS:
        v, n = _nearest_fill(g[k].values.astype(float), lon, lat)
        if k == 'AOD' and np.isnan(v).all():           # MODIS trống cả tháng (hiếm): điền tiếp
            v = prev[k].values.astype(float)
            rep.warnings.append('AOD trống cả tháng, dùng giá trị tháng trước')
        out[k] = v
        rep.filled[k] = n
    if not rep.era5_available:
        rep.warnings.append('ERA5-Land chưa phát hành: T2M và lượng mưa ghi "chưa có", vẫn hiển thị dự báo')

    # Kiểm tra cuối: không còn ô trống ở các biến bắt buộc
    for k in C.LANDSAT + ['NO2', 'CO', 'AOD']:
        n = int(np.isnan(out[k].values).sum())
        if n:
            raise CleanError(f'{k} còn {n} ô trống sau khi điền (tháng trước cũng trống?)')

    # 7. Đổi sang cột của bảng observation
    out['utfvi_class'] = utfvi_class(out.UTFVI.values)
    out['observed'] = observed
    out['obs_month'] = month
    out = out.rename(columns=C.DB_COLS)
    out['utfvi_class'] = out.utfvi_class.astype('Int64')
    return out[C.OBS_COLUMNS], rep
