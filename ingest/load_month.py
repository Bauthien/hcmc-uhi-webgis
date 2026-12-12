# ==========================================================================================
# FILE: ingest/load_month.py   -   NẠP 1 THÁNG VÀO POSTGRESQL (ghi tăng dần, không xóa dữ liệu cũ)
# Ai gọi: dashboard/management/commands/update_data.py
# ==========================================================================================
# load_month.py - nạp TĂNG DẦN 1 tháng vào PostgreSQL (khác load_to_postgres.py là xóa và nạp lại toàn bộ).
#
# Luồng load_month():
#   kiểm tra tháng hợp lệ -> đọc lưới + tháng trước từ CSDL -> clean_month() -> upsert vào observation
#   -> ghi month_info -> làm mới district_month -> tính lại app_meta -> ghi ingest_log -> commit.
# Tất cả nằm trong 1 giao dịch (transaction): lỗi ở bất kỳ bước nào thì CSDL giữ nguyên như trước.
#
# Hàm nhận 1 kết nối psycopg2 (không phụ thuộc Django) để dùng được từ lệnh manage.py, trang quản trị
# và lịch chạy hằng tháng.
import io
import json
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .clean import CleanError, clean_month, load_stats, read_csv


class IngestError(Exception):
    pass


# add_months(date(2025,12,1), 1) -> date(2026,1,1)
def add_months(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, 1)


# parse_month('2026-01') -> date(2026,1,1); sai dạng -> lỗi
def parse_month(s):
    try:
        y, m = map(int, str(s).replace('_', '-').split('-')[:2])
        return date(y, m, 1)
    except (ValueError, TypeError):
        raise IngestError(f'Tháng "{s}" không hợp lệ, dùng dạng YYYY-MM')


# ---------------- Đọc trạng thái ----------------
# Tạo các bảng phụ (month_info, ingest_log, forecast_archive...) nếu chưa có: postgres/ingest_schema.sql
def ensure_schema(cur):
    cur.execute((C.SQL_DIR / 'ingest_schema.sql').read_text(encoding='utf-8'))


# Tháng mới nhất đang có trong CSDL / tháng kế tiếp cần nạp
def last_month(cur):
    cur.execute('SELECT max(obs_month) FROM observation')
    return cur.fetchone()[0]


def next_month_to_load(cur):
    """Tháng tiếp theo cần nạp = tháng sau tháng mới nhất trong CSDL."""
    last = last_month(cur)
    return add_months(last, 1) if last else C.TRAIN_START


# Đọc tọa độ 1.981 ô và giá trị tháng trước (để điền ô thiếu)
def read_cells(cur):
    cur.execute('SELECT cell_id, lon, lat FROM grid_cell ORDER BY cell_id')
    return pd.DataFrame(cur.fetchall(), columns=['cell_id', 'lon', 'lat'])


def read_month_values(cur, month):
    cur.execute('SELECT cell_id, lst, ndvi, ndbi, tvdi, utfvi, no2, co, aod, aer_ai FROM observation '
                'WHERE obs_month = %s', (month,))
    df = pd.DataFrame(cur.fetchall(), columns=['cell_id', 'LST', 'NDVI', 'NDBI', 'TVDI', 'UTFVI', 'NO2', 'CO', 'AOD',
                                               'AER_AI'])
    return df.set_index('cell_id').astype(float)


# ---------------- Ghi dữ liệu ----------------
# _copy(): ghi nhanh DataFrame vào bảng bằng lệnh COPY của PostgreSQL
def _copy(cur, df, table, cols):
    buf = io.StringIO()
    df[cols].to_csv(buf, index=False, header=False, na_rep='')
    buf.seek(0)
    cur.copy_expert(f"COPY {table} ({','.join(cols)}) FROM STDIN WITH (FORMAT csv, NULL '')", buf)


# upsert_observation(): thêm mới hoặc ghi đè (INSERT ... ON CONFLICT) các dòng của 1 tháng
def upsert_observation(cur, df):
    """Ghi bằng bảng tạm + INSERT ... ON CONFLICT: tháng chưa có thì thêm, đã có thì cập nhật."""
    cols = C.OBS_COLUMNS
    cur.execute('CREATE TEMP TABLE stg_obs (LIKE observation) ON COMMIT DROP')
    _copy(cur, df, 'stg_obs', cols)
    sets = ', '.join(f'{c} = EXCLUDED.{c}' for c in cols if c not in ('cell_id', 'obs_month'))
    cur.execute(f"""INSERT INTO observation ({','.join(cols)}) SELECT {','.join(cols)} FROM stg_obs
                    ON CONFLICT (cell_id, obs_month) DO UPDATE SET {sets}""")
    return cur.rowcount


def refresh_views(cur):
    # CONCURRENTLY: web vẫn đọc được bản cũ trong lúc làm mới (cần chỉ mục UNIQUE idx_dm đã có trong views.sql)
    cur.execute('REFRESH MATERIALIZED VIEW CONCURRENTLY district_month')


# refresh_meta(): tính lại thông tin chung (danh sách tháng, tháng thiếu Landsat/ERA5) rồi đổi data_version
def refresh_meta(cur):
    """Tính lại các mục phụ thuộc dữ liệu trong app_meta từ chính CSDL (không còn lấy từ meta.json)."""
    cur.execute("SELECT value FROM app_meta WHERE key = 'meta'")
    row = cur.fetchone()
    meta = (json.loads(row[0]) if isinstance(row[0], str) else row[0]) if row else {}
    cur.execute('SELECT min(obs_month), max(obs_month) FROM observation')
    lo, hi = cur.fetchone()
    cur.execute("""SELECT obs_month FROM district_month GROUP BY obs_month
                   HAVING sum(n_observed) = 0 ORDER BY 1""")
    meta['history_range'] = [f'{lo:%Y-%m}', f'{hi:%Y-%m}'] if lo else []
    meta['months_without_landsat'] = [f'{r[0]:%Y-%m}' for r in cur.fetchall()]
    cur.execute('SELECT obs_month FROM month_info WHERE NOT era5_available ORDER BY 1')
    meta['months_without_era5'] = [f'{r[0]:%Y-%m}' for r in cur.fetchall()]
    meta['data_version'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    cur.execute("""INSERT INTO app_meta (key, value) VALUES ('meta', %s)
                   ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""",
                (json.dumps(meta, ensure_ascii=False),))
    return meta


# write_log(): ghi nhật ký vào bảng ingest_log (hiện ở trang quản trị)
def write_log(conn, action, month, status, n_rows=None, message='', user=None):
    """Ghi nhật ký bằng giao dịch riêng, để lỗi cũng được lưu lại."""
    with conn.cursor() as cur:
        ensure_schema(cur)
        cur.execute('INSERT INTO ingest_log (action, obs_month, status, n_rows, message, run_by) '
                    'VALUES (%s, %s, %s, %s, %s, %s)', (action, month, status, n_rows, message[:4000], user))
    conn.commit()


# ---------------- Hàm chính ----------------
# load_month(): HÀM CHÍNH - kiểm tra -> làm sạch (clean.py) -> ghi CSDL -> làm mới bảng tổng hợp -> ghi nhật ký
def load_month(conn, month, grid_file=None, win_file=None, force_source=None, replace=False,
               dry_run=False, user=None, data_source='csv'):
    """
    Nạp 1 tháng. grid_file/win_file: đường dẫn hoặc file tải lên; bỏ trống thì tìm trong data/raw.
    replace=True: cho phép nạp lại tháng MỚI NHẤT (ví dụ khi ERA5 vừa phát hành).
    Trả về (số dòng, CleanReport).
    """
    month = parse_month(month) if not isinstance(month, date) else month
    try:
        with conn.cursor() as cur:
            ensure_schema(cur)
            last = last_month(cur)
            if month < C.FIRST_UPDATABLE:
                raise IngestError(f'Dữ liệu {C.TRAIN_START:%m/%Y}-{C.TRAIN_END:%m/%Y} là tập huấn luyện cố định, '
                                  f'không được nạp đè. Chỉ cập nhật từ {C.FIRST_UPDATABLE:%m/%Y}.')
            if last is None or last < C.TRAIN_END:
                raise IngestError('CSDL chưa có đủ dữ liệu huấn luyện 2020-2025. Chạy load_to_postgres.py trước.')
            expected = add_months(last, 1)
            if month > expected:
                raise IngestError(f'Phải nạp lần lượt: tháng tiếp theo là {expected:%m/%Y} '
                                  f'(giá trị thiếu được điền từ tháng liền trước).')
            if month <= last and not replace:
                raise IngestError(f'Tháng {month:%m/%Y} đã có trong CSDL. Muốn nạp lại thì chọn "nạp lại".')
            if month < last:
                raise IngestError(f'Chỉ nạp lại được tháng mới nhất ({last:%m/%Y}), vì các tháng sau đã điền '
                                  f'giá trị thiếu dựa trên tháng này. Hãy xóa từ {month:%m/%Y} rồi nạp lại theo thứ tự, '
                                  f'hoặc chỉ cập nhật ERA5 (update_era5).')

            grid_file = grid_file or C.grid_path(month)
            if win_file is None and C.win_path(month).exists():
                win_file = C.win_path(month)
            if isinstance(grid_file, (str, Path)) and not Path(grid_file).exists():
                raise IngestError(f'Không thấy file {grid_file}')
            grid = read_csv(grid_file, month, 'GRID')
            win = read_csv(win_file, month, 'WIN') if win_file is not None else None

            cells = read_cells(cur)
            prev = read_month_values(cur, add_months(month, -1))
            df, rep = clean_month(month, grid, cells, prev, win, force_source, load_stats())

            if dry_run:
                conn.rollback()
                write_log(conn, 'load_month', month, 'dry_run', len(df), rep.summary(), user)
                return len(df), rep

            n = upsert_observation(cur, df)
            cur.execute("""INSERT INTO month_info (obs_month, ls_source, landsat_missing, n_observed, n_outlier,
                                                   era5_available, data_source, file_name, loaded_at, loaded_by)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now(), %s)
                           ON CONFLICT (obs_month) DO UPDATE SET ls_source = EXCLUDED.ls_source,
                               landsat_missing = EXCLUDED.landsat_missing, n_observed = EXCLUDED.n_observed,
                               n_outlier = EXCLUDED.n_outlier, era5_available = EXCLUDED.era5_available,
                               data_source = EXCLUDED.data_source, file_name = EXCLUDED.file_name,
                               loaded_at = now(), loaded_by = EXCLUDED.loaded_by""",
                        (month, rep.ls_source, rep.landsat_missing, rep.n_observed, rep.n_outlier,
                         rep.era5_available, data_source, getattr(grid_file, 'name', str(grid_file)), user))
            refresh_views(cur)
            refresh_meta(cur)
        conn.commit()
        write_log(conn, 'load_month', month, 'ok', n, rep.summary(), user)
        return n, rep
    except (IngestError, CleanError) as e:
        conn.rollback()
        write_log(conn, 'load_month', month, 'error', None, str(e), user)
        raise IngestError(str(e)) from None
    except Exception as e:
        conn.rollback()
        write_log(conn, 'load_month', month, 'error', None, f'{type(e).__name__}: {e}', user)
        raise


# update_era5(): chỉ cập nhật T2M, lượng mưa của tháng đã nạp (ERA5-Land phát hành trễ 2-3 tháng)
def update_era5(conn, month, grid_file=None, user=None):
    """ERA5-Land thường trễ 2-3 tháng: khi đã có thì chỉ cập nhật T2M và mưa của tháng cũ,
    không đụng tới Landsat (nên không ảnh hưởng các tháng sau)."""
    from .clean import _nearest_fill
    month = parse_month(month) if not isinstance(month, date) else month
    try:
        with conn.cursor() as cur:
            ensure_schema(cur)
            cur.execute('SELECT 1 FROM observation WHERE obs_month = %s LIMIT 1', (month,))
            if not cur.fetchone():
                raise IngestError(f'Tháng {month:%m/%Y} chưa được nạp')
            grid = read_csv(grid_file or C.grid_path(month), month, 'GRID')
            cells = read_cells(cur)
            g = grid.set_index('cell_id').reindex(cells.cell_id)
            if g[C.ERA5_VARS].isna().all().all():
                raise IngestError(f'File vẫn chưa có ERA5-Land cho {month:%m/%Y}')
            upd = pd.DataFrame({'cell_id': cells.cell_id})
            cols = [C.DB_COLS[k] for k in C.ERA5_ALL]
            for k in C.ERA5_ALL:
                v = g[k].values.astype(float) if k in g else np.full(len(cells), np.nan)
                upd[C.DB_COLS[k]], _ = _nearest_fill(v, cells.lon.values, cells.lat.values)
            cur.execute(f'CREATE TEMP TABLE stg_era5 (cell_id text, {", ".join(c + " real" for c in cols)}) '
                        'ON COMMIT DROP')
            _copy(cur, upd, 'stg_era5', ['cell_id'] + cols)
            cur.execute(f"""UPDATE observation o SET {", ".join(f"{c} = s.{c}" for c in cols)} FROM stg_era5 s
                            WHERE o.cell_id = s.cell_id AND o.obs_month = %s""", (month,))
            n = cur.rowcount
            cur.execute('UPDATE month_info SET era5_available = true WHERE obs_month = %s', (month,))
            refresh_views(cur)
            refresh_meta(cur)
        conn.commit()
        write_log(conn, 'update_era5', month, 'ok', n, f'{month:%Y-%m}: đã cập nhật T2M, lượng mưa', user)
        return n
    except (IngestError, CleanError) as e:
        conn.rollback()
        write_log(conn, 'update_era5', month, 'error', None, str(e), user)
        raise IngestError(str(e)) from None


# backfill_extra(): (chạy 1 lần) điền biến phụ AER_AI, RH, WIND cho dữ liệu cũ
def backfill_extra(conn, user=None):
    """Điền AER_AI, RH, WIND cho các tháng cũ (load_to_postgres.py không nạp 3 biến này) từ
    data/processed/dataset_monthly_final.csv - đúng giá trị Colab đã dùng để huấn luyện."""
    cols = ['cell_id', 'date'] + C.EXTRA_VARS
    f = pd.read_csv(C.FINAL_DATASET, encoding='utf-8-sig', usecols=cols)
    f = f.rename(columns={'date': 'obs_month', **{k: C.DB_COLS[k] for k in C.EXTRA_VARS}})
    db_cols = [C.DB_COLS[k] for k in C.EXTRA_VARS]
    with conn.cursor() as cur:
        ensure_schema(cur)
        cur.execute(f'CREATE TEMP TABLE stg_extra (cell_id text, obs_month date, '
                    f'{", ".join(c + " real" for c in db_cols)}) ON COMMIT DROP')
        _copy(cur, f, 'stg_extra', ['cell_id', 'obs_month'] + db_cols)
        cur.execute(f"""UPDATE observation o SET {", ".join(f"{c} = s.{c}" for c in db_cols)} FROM stg_extra s
                        WHERE o.cell_id = s.cell_id AND o.obs_month = s.obs_month AND o.aer_ai IS NULL""")
        n = cur.rowcount
    conn.commit()
    write_log(conn, 'backfill', None, 'ok', n, f'Điền AER_AI, RH, WIND cho {n:,} dòng cũ', user)
    return n


# reset_after(): (chế độ trình diễn) xóa mọi tháng sau mốc, giữ nguyên 2020-2025
def reset_after(conn, month, user=None):
    """Xóa các tháng SAU `month` (không bao giờ xóa 2020-2025). Dùng để demo: đưa CSDL về hết 12/2025
    rồi nạp lại từng tháng 2026. Chỉ xóa observation và month_info; bảng dự báo xử lý ở bước sau."""
    month = parse_month(month) if not isinstance(month, date) else month
    if month < C.TRAIN_END:
        raise IngestError(f'Không được xóa dữ liệu huấn luyện: chỉ xóa sau {C.TRAIN_END:%m/%Y}')
    with conn.cursor() as cur:
        ensure_schema(cur)
        cur.execute('DELETE FROM observation WHERE obs_month > %s', (month,))
        n = cur.rowcount
        cur.execute('DELETE FROM month_info WHERE obs_month > %s', (month,))
        # Kiểm định và dự báo đã lưu của các tháng bị xóa sẽ được tạo lại khi nạp lại theo thứ tự
        cur.execute('DELETE FROM validation_2026 WHERE obs_month > %s', (month,))
        cur.execute('DELETE FROM forecast_archive WHERE issued_month > %s', (month,))
        refresh_views(cur)
        refresh_meta(cur)
    conn.commit()
    write_log(conn, 'reset', month, 'ok', n, f'Xóa {n} dòng observation sau {month:%m/%Y}', user)
    return n
