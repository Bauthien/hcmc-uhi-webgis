# ==========================================================================================
# FILE: ingest/config.py   -   HẰNG SỐ DÙNG CHUNG cho nạp dữ liệu + dự báo
#   Đường dẫn thư mục, danh sách chỉ số dự báo, mốc thời gian, ngưỡng làm sạch, tên cột CSDL.
#   [SUA-DU-BAO] Đổi tháng dự báo xa nhất: FORECAST_END. Đổi chỉ số được dự báo: FORECAST_TARGETS.
#   [SUA-LAM-SACH] Đổi ngưỡng làm sạch: WIN_IF_MISSING, BAD_IF_MISSING, VALID_RANGE, OUTLIER_K...
# ==========================================================================================
# config.py - hằng số và đường dẫn dùng chung cho việc nạp dữ liệu tăng dần theo tháng.
# Mọi quy tắc làm sạch ở đây lấy đúng theo quy trình 2020-2025 trên Colab (BAN_GIAO mục 5),
# để tháng mới được xử lý giống hệt dữ liệu đã dùng huấn luyện mô hình.
import os
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = Path(os.environ.get('UHI_RAW_DIR', BASE_DIR / 'data' / 'raw' / 'monthly'))        # GRID_YYYY_MM.csv
WIN_DIR = Path(os.environ.get('UHI_WIN_DIR', BASE_DIR / 'data' / 'raw' / 'monthly_win'))    # WIN_YYYY_MM.csv (ghép 3 tháng)
PROCESSED_DIR = BASE_DIR / 'data' / 'processed'
FINAL_DATASET = PROCESSED_DIR / 'dataset_monthly_final.csv'        # đầu ra Colab 2020-2026, chỉ dùng để tính thống kê
MODELS_DIR = BASE_DIR / 'models'
CLEAN_STATS_CELL = MODELS_DIR / 'clean_stats_cell.csv'             # thống kê theo ô (đóng băng từ 2020-2025)
CLEAN_STATS_MONTH = MODELS_DIR / 'clean_stats_month.json'          # thống kê cấp tháng (đóng băng)
FORECAST_MODEL_DIR = MODELS_DIR / 'forecast'                       # 10 chỉ số x 4 tầm = 40 mô hình XGBoost
SQL_DIR = BASE_DIR / 'postgres'

# Dự báo cuốn chiếu
# [SUA-CHI-SO] [SUA-DU-BAO] Các chỉ số có mô hình dự báo (mỗi chỉ số cần 4 file models/forecast/<CHỈ SỐ>_h1..h4.ubj)
FORECAST_TARGETS = ['UTFVI', 'TVDI', 'NDVI', 'LST', 'NO2', 'CO', 'AOD', 'NDBI', 'T2M', 'PRECIP']
HORIZONS = [1, 2, 3, 4]                  # tầm dùng XGBoost (đã kiểm định 4 giai đoạn)
FORECAST_END = date(2027, 12, 1)         # dự báo xa nhất (thầy yêu cầu hết năm 2027)
CLIP = {'TVDI': (0, 1), 'NDVI': (-1, 1), 'NDBI': (-1, 1), 'PRECIP': (0, None)}   # như Cell 22d, 22b

# Giai đoạn huấn luyện cố định: 01/2020-12/2025. Không cho nạp đè các tháng này.
TRAIN_START = date(2020, 1, 1)
TRAIN_END = date(2025, 12, 1)
FIRST_UPDATABLE = date(2026, 1, 1)
MONTH_STATS_END = date(2026, 9, 1)     # phạm vi Colab cell 9 đã dùng để tính ngưỡng tháng bất thường

# Biến Landsat (cùng nguồn ảnh, cùng bị mây che) và biến khác
LANDSAT = ['LST', 'NDVI', 'NDBI', 'TVDI', 'UTFVI']
FFILL_VARS = ['NO2', 'CO', 'AER_AI']       # thiếu thì lấy giá trị tháng trước của chính ô đó (Sentinel-5P)
NEAREST_VARS = ['AOD', 'T2M', 'PRECIP', 'RH', 'WIND']   # thiếu thì lấy ô gần nhất cùng tháng (MODIS, ERA5-Land)
ERA5_VARS = ['T2M', 'PRECIP']
ERA5_ALL = ['T2M', 'PRECIP', 'RH', 'WIND']
EXTRA_VARS = ['AER_AI', 'RH', 'WIND']      # biến phụ: không hiển thị trên web, chỉ làm đặc trưng cho mô hình
REQUIRED_COLS = ['cell_id'] + LANDSAT + ['NO2', 'CO', 'AOD', 'T2M', 'PRECIP']     # file thủ công tối thiểu

# Ngưỡng làm sạch
WIN_IF_MISSING = 0.20          # thiếu LST > 20% số ô -> dùng ảnh ghép 3 tháng
BAD_IF_MISSING = 0.50          # sau khi ghép vẫn thiếu > 50% -> loại tháng
BAD_ERA5_Z = 3.0               # (LST - T2M) lệch > 3 độ lệch chuẩn robust so với cùng tháng các năm -> loại tháng (cell 9)
VALID_RANGE = {'LST': (20.0, 55.0), 'NDVI': (-0.6, 0.95)}
OUTLIER_VARS = ['LST', 'NDVI']
OUTLIER_K = 4.0                # ngoại lai > 4 x MAD theo ô
MAD_FLOOR = {'LST': 1.0, 'NDVI': 0.03}   # MAD tối thiểu (Colab cell 11), tránh ô quá ổn định bị gắn cờ oan
MAD_SCALE = 1.4826             # đổi MAD thành độ lệch chuẩn robust
# Ngưỡng chia 6 mức UTFVI: <=0 | 0-0,005 | 0,005-0,01 | 0,01-0,015 | 0,015-0,02 | >0,02
UTFVI_THRESHOLDS = [0, 0.005, 0.01, 0.015, 0.02]

# Tên cột trong bảng observation
DB_COLS = {'LST': 'lst', 'NDVI': 'ndvi', 'NDBI': 'ndbi', 'TVDI': 'tvdi', 'UTFVI': 'utfvi',
           'NO2': 'no2', 'CO': 'co', 'AOD': 'aod', 'T2M': 't2m', 'PRECIP': 'precip',
           'AER_AI': 'aer_ai', 'RH': 'rh', 'WIND': 'wind'}
OBS_COLUMNS = ['cell_id', 'obs_month', 'lst', 'ndvi', 'ndbi', 'tvdi', 'utfvi', 'utfvi_class',
               'no2', 'co', 'aod', 't2m', 'precip', 'aer_ai', 'rh', 'wind', 'observed']


# landsat_table(): đọc bảng tháng, thiếu nhiều thì thay bằng ảnh ghép 3 tháng
def landsat_table(month):
    """Bảng Landsat của tháng như Colab cell 8: thiếu LST > 20% thì thay bằng ảnh ghép 3 tháng (nếu có)."""
    import pandas as pd
    g = pd.read_csv(grid_path(month), encoding='utf-8-sig')
    src = 'month'
    if g.LST.isna().mean() > WIN_IF_MISSING and win_path(month).exists():
        w = pd.read_csv(win_path(month), encoding='utf-8-sig').set_index('cell_id')
        g = g.set_index('cell_id')
        g[LANDSAT] = w.reindex(g.index)[LANDSAT]
        g, src = g.reset_index(), 'win3'
    return g, src


# Đường dẫn file dữ liệu tháng: data/raw/monthly/GRID_YYYY_MM.csv và data/raw/monthly_win/WIN_YYYY_MM.csv
def grid_path(month):
    return RAW_DIR / f'GRID_{month:%Y_%m}.csv'


def win_path(month):
    return WIN_DIR / f'WIN_{month:%Y_%m}.csv'
