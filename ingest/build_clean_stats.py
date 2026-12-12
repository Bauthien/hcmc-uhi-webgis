# FILE: ingest/build_clean_stats.py - CHẠY 1 LẦN để tạo models/clean_stats_cell.csv và clean_stats_month.json (dùng bởi clean.py)
# build_clean_stats.py - tính 1 lần các thống kê làm sạch từ tập huấn luyện 01/2020-12/2025 rồi lưu ra file.
# Cách dùng:  python -m ingest.build_clean_stats
#
# Vì sao cần "đóng băng"? Quy tắc ngoại lai so sánh giá trị mới với trung vị và MAD của CHÍNH Ô ĐÓ trong
# giai đoạn huấn luyện. Nếu mỗi tháng mới lại tính lại thống kê thì dữ liệu kiểm thử ảnh hưởng ngược
# vào quy tắc làm sạch (rò rỉ dữ liệu). Nên ta tính một lần trên 2020-2025 và giữ cố định.
import json
from datetime import date

import numpy as np
import pandas as pd

from . import config as C


def main():
    f = pd.read_csv(C.FINAL_DATASET, encoding='utf-8-sig', parse_dates=['date'])
    f = f.sort_values(['cell_id', 'date']).reset_index(drop=True)
    train = (f.date <= pd.Timestamp(C.TRAIN_END)) & (f.ls_source != 'bad')
    in_range = np.ones(len(f), bool)
    for k, (lo, hi) in C.VALID_RANGE.items():
        in_range &= f[f'{k}_raw'].between(lo, hi).values

    # 1) Theo ô: độ lệch so với trung vị toàn TP cùng tháng -> trung vị và MAD của độ lệch đó
    out = pd.DataFrame({'cell_id': sorted(f.cell_id.unique())}).set_index('cell_id')
    for k in C.OUTLIER_VARS:
        raw = f[f'{k}_raw'].where(in_range)
        anom = raw - raw.groupby(f.date).transform('median')
        t = anom.where(train)
        med = t.groupby(f.cell_id).median()
        mad = (t - f.cell_id.map(med)).abs().groupby(f.cell_id).median() * C.MAD_SCALE
        out[f'{k.lower()}_med'] = med
        out[f'{k.lower()}_mad'] = mad.clip(lower=C.MAD_FLOOR[k])     # mức sàn như cell 11
    out.reset_index().to_csv(C.CLEAN_STATS_CELL, index=False)

    # 2) Cấp tháng (Colab cell 9): chênh = LST trung bình - T2M trung bình; lệch = chênh - trung vị chênh của
    #    cùng tháng dương lịch các năm; z = lệch chuẩn hóa robust. Tính từ file thô GRID/WIN (trước làm sạch).
    # Colab cell 9 đã tính trên toàn bộ 81 tháng 01/2020-09/2026 (09/2026 chưa có T2M nên tự bị bỏ qua).
    # Giữ đúng phạm vi đó để danh sách tháng bị loại trùng với báo cáo; sau đó các tham số này cố định.
    rows, mo = [], C.TRAIN_START
    while mo <= C.MONTH_STATS_END and C.grid_path(mo).exists():
        g, src = C.landsat_table(mo)
        rows.append({'month': mo, 'cal': mo.month, 'src': src, 'miss': g.LST.isna().mean(),
                     'chenh': g.LST.mean() - g.T2M.mean()})
        mo = date(mo.year + mo.month // 12, mo.month % 12 + 1, 1)
    m = pd.DataFrame(rows)
    clim = m.groupby('cal').chenh.median()
    m['lech'] = m.chenh - m.cal.map(clim)
    lech_med = float(m.lech.median())
    lech_sd = float((m.lech - lech_med).abs().median() * C.MAD_SCALE)
    m['z'] = (m.lech - lech_med) / lech_sd
    bad = m[(m.miss > C.BAD_IF_MISSING) | (m.z.abs() > C.BAD_ERA5_Z)]
    print(m.assign(z=m.z.round(2)).loc[m.z.abs() > 2.5, ['month', 'src', 'z']].to_string(index=False))
    stats = {'chenh_clim': {str(k): float(v) for k, v in clim.items()}, 'lech_median': lech_med,
             'lech_robust_sd': lech_sd, 'months_used': f'{m.month.min():%Y-%m}..{m.month.max():%Y-%m}',
             'bad_months_train': [f'{x:%Y-%m}' for x in bad.month],
             'note': 'Đúng tham số Colab cell 9 (tính trên 01/2020-09/2026); giữ cố định cho các tháng mới'}
    C.CLEAN_STATS_MONTH.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Đã lưu {C.CLEAN_STATS_CELL.name} ({len(out)} ô) và {C.CLEAN_STATS_MONTH.name}')
    print('Tháng bị loại theo quy tắc (2020-2025):', stats['bad_months_train'])


if __name__ == '__main__':
    main()
