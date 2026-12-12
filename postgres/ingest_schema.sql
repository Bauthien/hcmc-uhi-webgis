-- ingest_schema.sql : bảng phục vụ cập nhật dữ liệu theo tháng (chạy lặp lại nhiều lần vẫn an toàn).
-- Không nằm trong schema.sql nên chạy lại load_to_postgres.py không xóa nhật ký.

-- Trạng thái hiện tại của từng tháng 2026 trở đi (mỗi tháng 1 dòng, nạp lại thì cập nhật)
CREATE TABLE IF NOT EXISTS month_info (
    obs_month       date PRIMARY KEY,
    ls_source       text NOT NULL,        -- month = ảnh trong tháng, win3 = ảnh ghép 3 tháng, bad = tháng bị loại
    landsat_missing real,                 -- tỉ lệ ô thiếu LST trong ảnh đã chọn
    n_observed      integer,              -- số ô có giá trị Landsat quan sát thật
    n_outlier       integer,              -- số ô bị loại do ngoài khoảng hoặc ngoại lai
    era5_available  boolean NOT NULL,     -- false: ERA5-Land chưa phát hành, T2M và mưa để trống
    data_source     text NOT NULL,        -- csv (tải lên / thư mục data/raw) hoặc gee
    file_name       text,
    loaded_at       timestamptz NOT NULL DEFAULT now(),
    loaded_by       text
);

-- Nhật ký mọi lần chạy (kể cả lỗi), để trang quản trị hiển thị
CREATE TABLE IF NOT EXISTS ingest_log (
    log_id      bigserial PRIMARY KEY,
    run_at      timestamptz NOT NULL DEFAULT now(),
    action      text NOT NULL,           -- load_month, update_era5, reset, forecast, train, backfill
    obs_month   date,
    status      text NOT NULL,           -- ok, error, dry_run
    n_rows      integer,
    message     text,
    run_by      text
);
CREATE INDEX IF NOT EXISTS idx_ingest_log_run ON ingest_log (run_at DESC);

-- Biến phụ chỉ dùng làm đặc trưng cho mô hình dự báo (không hiển thị trên web)
ALTER TABLE observation ADD COLUMN IF NOT EXISTS aer_ai real;   -- chỉ số sol khí hấp thụ (Sentinel-5P)
ALTER TABLE observation ADD COLUMN IF NOT EXISTS rh real;       -- độ ẩm tương đối (ERA5-Land, %)
ALTER TABLE observation ADD COLUMN IF NOT EXISTS wind real;     -- tốc độ gió (ERA5-Land, m/s)

-- Bảng forecast = dự báo HIỆN HÀNH mà web hiển thị (làm mới sau mỗi lần cập nhật).
-- method: xgb = mô hình XGBoost (tầm 1-4 tháng), climatology = đường cơ sở khí hậu (tầm >= 5, độ tin cậy thấp)
ALTER TABLE forecast ADD COLUMN IF NOT EXISTS method text;
ALTER TABLE forecast ADD COLUMN IF NOT EXISTS issued_month date;   -- dự báo được lập từ dữ liệu đến tháng này

-- Lưu lại MỌI dự báo đã phát hành (không ghi đè), để đối chiếu dự báo cũ với số thật về sau.
-- Chỉ lưu tầm 1-4 tháng (tầm xa là khí hậu, không đổi giữa các lần chạy).
CREATE TABLE IF NOT EXISTS forecast_archive (
    issued_month  date NOT NULL,
    cell_id       text NOT NULL,
    indicator     text NOT NULL,
    target_month  date NOT NULL,
    horizon       smallint NOT NULL,
    forecast      real,
    lower         real,
    upper         real,
    climatology   real,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (issued_month, indicator, target_month, cell_id)
);
CREATE INDEX IF NOT EXISTS idx_fca_target ON forecast_archive (indicator, target_month, horizon);
