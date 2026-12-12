# ==========================================================================================
# FILE: dashboard/management/commands/update_data.py   -   LỆNH LÕI CẬP NHẬT DỮ LIỆU
# Chạy bằng: python manage.py update_data --<tùy chọn>   (hoặc bấm nút ở trang quản trị -> quantri/jobs.py gọi lệnh này)
# LUỒNG 1 THÁNG: đọc file / lấy từ GEE -> làm sạch (ingest/clean.py) -> ghi CSDL (ingest/load_month.py)
#              -> kiểm định dự báo cũ + dự báo lại (ingest/forecast_service.py)
# MỤC LỤC: connect, Command.add_arguments (các tùy chọn), handle (phân nhánh), fetch/_fetch_months/_fetch_era5,
#          forecast, after_load, load_one, load_all, status
# ==========================================================================================
# update_data.py - lệnh lõi cập nhật dữ liệu theo tháng. Nút "Cập nhật" trên trang quản trị và lịch chạy
# hằng tháng (Task Scheduler) đều gọi lệnh này, nên chỉ có MỘT chỗ chứa logic.
#
# Ví dụ (PowerShell, trong thư mục dự án, đã kích hoạt .venv):
#   python manage.py update_data --status                     # xem CSDL đang có đến tháng nào
#   python manage.py update_data --next                       # nạp tháng kế tiếp từ data/raw/monthly
#   python manage.py update_data --month 2026-01 --csv D:\GRID_2026_01.csv   # nạp từ file chỉ định
#   python manage.py update_data --next --dry-run             # chỉ kiểm tra file, không ghi CSDL
#   python manage.py update_data --all                        # nạp liên tiếp mọi tháng còn file
#   python manage.py update_data --month 2026-09 --era5-only  # ERA5 vừa có: chỉ cập nhật T2M, mưa
#   python manage.py update_data --reset-after 2025-12 --yes  # DEMO: xóa mọi tháng 2026 (giữ 2020-2025)
#   python manage.py update_data --backfill-extra             # 1 lần: điền AER_AI, RH, WIND cho dữ liệu cũ
#   python manage.py update_data --train                      # 1 lần: huấn luyện 40 mô hình trên 2020-2025
#   python manage.py update_data --forecast                   # chỉ chạy lại dự báo (đến mốc đã lưu, mặc định 12/2027)
#   python manage.py update_data --forecast --until 2028-06 --targets LST,NDVI   # dự báo theo yêu cầu
# Sau mỗi lần nạp tháng (trừ --dry-run, --no-forecast): ghép dự báo cũ với số thật -> kiểm định,
# rồi dự báo lại từ tháng mới nhất đến 12/2027 (dự báo cuốn chiếu).
import psycopg2
from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError

from ingest import config as C
from ingest.forecast_service import ForecastError, models_ready, record_validation, run_forecast, train_models
from ingest import gee_fetch as gee
from ingest.load_month import (IngestError, add_months, backfill_extra, last_month, load_month,
                               next_month_to_load, parse_month, reset_after, update_era5, write_log)


# Mã khóa của PostgreSQL để 2 lần cập nhật không chạy chồng lên nhau
UPDATE_LOCK_ID = 2026_0001      # mã khóa advisory lock dùng chung cho mọi lần cập nhật


def connect():
    """Kết nối psycopg2 riêng (lấy thông số từ settings), để giao dịch nạp dữ liệu độc lập với Django."""
    db = settings.DATABASES['default']
    conn = psycopg2.connect(dbname=db['NAME'], user=db['USER'], password=db['PASSWORD'] or None,
                            host=db['HOST'], port=db['PORT'])
    conn.set_client_encoding('UTF8')
    return conn


class Command(BaseCommand):
    help = 'Cập nhật dữ liệu theo tháng (nạp tăng dần từ CSV, sau này từ GEE)'

    # add_arguments(): khai báo các tùy chọn dòng lệnh (--next, --all, --month, --forecast, ...)
    def add_arguments(self, p):
        # Nhóm 'chỉ được chọn 1': mỗi lần chạy làm đúng 1 việc chính
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument('--status', action='store_true', help='xem trạng thái dữ liệu')
        g.add_argument('--next', action='store_true', help='nạp tháng kế tiếp')
        g.add_argument('--all', action='store_true', help='nạp liên tiếp đến khi hết file')
        g.add_argument('--month', help='tháng cần nạp, dạng YYYY-MM')
        g.add_argument('--reset-after', help='xóa các tháng sau tháng này (YYYY-MM, >= 2025-12)')
        g.add_argument('--train', action='store_true', help='huấn luyện lại mô hình dự báo (2020-2025)')
        g.add_argument('--forecast', action='store_true', help='chỉ chạy lại dự báo')
        g.add_argument('--backfill-extra', action='store_true', help='điền AER_AI, RH, WIND cho tháng cũ')
        g.add_argument('--fetch', action='store_true',
                       help='TỰ LẤY dữ liệu mới từ Google Earth Engine rồi cập nhật (nút bấm + lịch hằng tháng)')
        g.add_argument('--gee-download', metavar='YYYY-MM',
                       help='chỉ tải 1 tháng từ GEE ra file (không ghi CSDL), dùng để kiểm tra')
        # Các tùy chọn phụ, dùng kèm việc chính
        p.add_argument('--refetch', action='store_true', help='với --fetch: lấy lại từ GEE kể cả khi đã có file')
        p.add_argument('--no-forecast', action='store_true', help='nạp dữ liệu nhưng không dự báo lại')
        p.add_argument('--targets', help='chỉ huấn luyện / dự báo các chỉ số này, cách nhau dấu phẩy')
        p.add_argument('--until', help='dự báo đến tháng này (YYYY-MM), được ghi nhớ cho các lần sau')
        p.add_argument('--to', help='với --all / --fetch: chỉ nạp ĐẾN tháng này (YYYY-MM) rồi dừng')
        p.add_argument('--csv', help='file GRID_YYYY_MM.csv (mặc định tìm trong data/raw/monthly)')
        p.add_argument('--win', help='file WIN_YYYY_MM.csv ảnh ghép 3 tháng (mặc định tìm trong data/raw/monthly_win)')
        p.add_argument('--source', choices=['month', 'win3', 'bad'], help='admin chọn tay nguồn Landsat')
        p.add_argument('--replace', action='store_true', help='nạp lại tháng mới nhất')
        p.add_argument('--era5-only', action='store_true', help='chỉ cập nhật T2M, lượng mưa của tháng đã nạp')
        p.add_argument('--dry-run', action='store_true', help='chỉ kiểm tra, không ghi CSDL')
        p.add_argument('--yes', action='store_true', help='xác nhận thao tác xóa')
        p.add_argument('--user', default='manage.py', help='tên người chạy, ghi vào nhật ký')
        p.add_argument('--job-id', type=int, help='(nội bộ) mã tác vụ trên trang quản trị, để nhận lệnh dừng')

    # handle(): ĐIỂM VÀO của lệnh - đọc tùy chọn rồi gọi đúng hàm xử lý
    def handle(self, *args, **o):
        conn = connect()
        try:
            if o['status']:
                return self.status(conn)
            if o['gee_download']:                       # chỉ tải file, không đụng CSDL
                info = gee.fetch_month(parse_month(o['gee_download']), log=self.stdout.write,
                                       out_dir=C.BASE_DIR / 'data' / 'raw' / 'gee_test')
                self.stdout.write(self.style.SUCCESS(f'Đã ghi {info["file"]}' +
                                                     (f' và {info["win_file"]}' if info['win_file'] else '')))
                return
            # Khóa của PostgreSQL: lịch chạy hằng tháng và nút bấm không thể ghi dữ liệu cùng lúc
            if not o['dry_run']:
                with conn.cursor() as cur:
                    cur.execute('SELECT pg_try_advisory_lock(%s)', (UPDATE_LOCK_ID,))
                    if not cur.fetchone()[0]:
                        raise CommandError('Đang có một tiến trình cập nhật khác chạy (nút bấm hoặc lịch tự động). '
                                           'Hãy chờ tiến trình đó xong.')
                conn.commit()
            # Phân nhánh theo việc chính được chọn
            if o['backfill_extra']:
                n = backfill_extra(conn, o['user'])
                self.stdout.write(self.style.SUCCESS(f'Đã điền AER_AI, RH, WIND cho {n:,} dòng'))
            elif o['train']:
                targets = o['targets'].upper().split(',') if o['targets'] else None
                self.stdout.write('Huấn luyện mô hình trên 01/2020-12/2025 (có thể mất vài chục phút)...')
                train_models(conn, targets, o['user'], progress=self.stdout.write)
                self.stdout.write(self.style.SUCCESS(f'Đã lưu mô hình vào {C.FORECAST_MODEL_DIR}'))
            elif o['forecast']:
                self.forecast(conn, o)
            elif o['reset_after']:
                if not o['yes']:
                    raise CommandError('Thao tác xóa dữ liệu: thêm --yes để xác nhận')
                n = reset_after(conn, o['reset_after'], o['user'])
                self.stdout.write(self.style.WARNING(f'Đã xóa {n:,} dòng sau {o["reset_after"]}'))
                self.forecast(conn, o)
            elif o['all']:
                self.load_all(conn, o)
            elif o['fetch']:
                self.fetch(conn, o)
            else:
                with conn.cursor() as cur:
                    month = parse_month(o['month']) if o['month'] else next_month_to_load(cur)
                if o['era5_only']:
                    csv = o['csv']
                    if not csv:                       # nút "Cập nhật T2M, lượng mưa": hỏi thẳng GEE
                        self.stdout.write(f'Hỏi Google Earth Engine: ERA5-Land {month:%m/%Y} đã phát hành chưa...')
                        csv = gee.fetch_era5(month, log=self.stdout.write)
                        if csv is None:
                            raise CommandError(f'ERA5-Land tháng {month:%m/%Y} chưa phát hành trên GEE '
                                               '(thường trễ 2-3 tháng). Giữ "chưa có", thử lại sau.')
                    n = update_era5(conn, month, csv, o['user'])
                    self.stdout.write(self.style.SUCCESS(f'Cập nhật ERA5 {month:%m/%Y}: {n:,} ô'))
                    self.after_load(conn, month, o)
                else:
                    self.load_one(conn, month, o)
                    self.after_load(conn, month, o)
            # Xóa bộ đệm (web tự nhận dữ liệu mới qua data_version)
            cache.clear()       # chỉ có tác dụng nếu cùng tiến trình; web tự nhận qua data_version
        # Lỗi nghiệp vụ -> CommandError (trang quản trị hiện chữ đỏ)
        except (IngestError, ForecastError, gee.GEEError) as e:
            raise CommandError(str(e))
        finally:
            conn.close()

    def stop_requested(self, o):
        """Admin bấm "Dừng" trên trang quản trị -> dừng TRƯỚC khi bắt đầu tháng kế tiếp (không cắt ngang 1 tháng)."""
        if not o.get('job_id'):
            return False
        from quantri.models import Job
        return Job.objects.filter(pk=o['job_id'], cancel_requested=True).exists()

    def fetch(self, conn, o):
        """Cập nhật tự động từ nguồn vệ tinh (Google Earth Engine), lần lượt:
        (1) các tháng tiếp theo đã kết thúc đủ ngày: có file thì dùng file, chưa có thì GEE tính -> làm sạch
            -> ghi CSDL -> kiểm định -> dự báo lại (sau MỖI tháng);
        (2) mọi tháng đã nạp mà còn thiếu ERA5-Land: hỏi GEE, đã phát hành thì bổ sung T2M, mưa;
        (3) có bổ sung ERA5 thì dự báo lại 1 lần nữa."""
        w = self.stdout.write
        self.n_loaded, gee_error = 0, None
        try:
            gee.connect()
        except gee.GEEError as e:                 # không có GEE: vẫn nạp các tháng đã có file, rồi báo lỗi
            gee_error = e
            w(self.style.WARNING(f'Không kết nối được GEE: {e}'))
        try:
            self._fetch_months(conn, o, gee_error is None)
            if gee_error is None and not self.stop_requested(o) and self._fetch_era5(conn, o):
                self.forecast(conn, o)
        except gee.GEEError as e:             # tháng nào nạp xong đều đã được dự báo lại, dữ liệu không dở dang
            gee_error = e
        if gee_error is not None:
            write_log(conn, 'gee_fetch', None, 'error', None, str(gee_error), o['user'])
            raise gee_error
        w(self.style.SUCCESS(f'Hoàn tất: đã cập nhật {self.n_loaded} tháng mới.') if self.n_loaded
          else 'Không có tháng dữ liệu mới.')

    def _fetch_months(self, conn, o, gee_ok):
        w = self.stdout.write
        while True:
            if self.stop_requested(o):
                w(self.style.WARNING('Đã dừng theo yêu cầu của quản trị viên (các tháng đã nạp được giữ nguyên).'))
                return
            with conn.cursor() as cur:
                month = next_month_to_load(cur)
            if o.get('to') and month > parse_month(o['to']):
                w(self.style.SUCCESS(f'Đã nạp đến {parse_month(o["to"]):%m/%Y} như yêu cầu, dừng.'))
                return
            ready, when = gee.month_ready(month)
            has_file = C.grid_path(month).exists()
            if not ready and not has_file:
                w(f'Tháng {month:%m/%Y} chưa kết thúc đủ {gee.LAG_DAYS} ngày để vệ tinh có đủ ảnh; '
                  f'sẽ lấy được từ {when:%d/%m/%Y}. Dữ liệu đã cập nhật đến tháng mới nhất có thể.')
                return
            if has_file and not o['refetch']:
                w(f'{month:%m/%Y}: đã có file {C.grid_path(month).name}, dùng file này.')
            elif not gee_ok:
                raise gee.GEEError(f'Cần lấy {month:%m/%Y} từ vệ tinh nhưng chưa kết nối được GEE '
                                   '(chạy: earthengine authenticate). Có thể dùng "Nhập dữ liệu CSV" thay thế.')
            else:
                info = gee.fetch_month(month, log=w)
                write_log(conn, 'gee_fetch', month, 'ok', None,
                          f'GEE: {info["file"]}, {info["n_landsat"]} cảnh Landsat, LST thiếu {info["lst_missing"]:.0%}, '
                          f'ERA5 {"có" if info["era5"] else "chưa có"}', o['user'])
            self.load_one(conn, month, {**o, 'csv': None, 'win': None, 'replace': False, 'source': None})
            # Kiểm định rồi dự báo lại NGAY sau mỗi tháng: tháng sau mới có "dự báo trước 1 tháng" để đối chiếu
            self.after_load(conn, month, o)
            self.n_loaded += 1

    def _fetch_era5(self, conn, o):
        """Các tháng đã nạp nhưng ERA5-Land chưa phát hành lúc nạp: hỏi lại GEE. Trả về True nếu có bổ sung."""
        w = self.stdout.write
        with conn.cursor() as cur:
            cur.execute('SELECT obs_month FROM month_info WHERE NOT era5_available ORDER BY obs_month')
            months = [r[0] for r in cur.fetchall()]
        added = False
        for m in months:
            w(f'Kiểm tra ERA5-Land tháng {m:%m/%Y} trên GEE...')
            path = gee.fetch_era5(m, log=w)
            if path is None:
                w(f'  ERA5-Land {m:%m/%Y} vẫn chưa phát hành, giữ "chưa có".')
                continue
            n = update_era5(conn, m, path, o['user'])
            w(self.style.SUCCESS(f'  Đã bổ sung nhiệt độ không khí, lượng mưa tháng {m:%m/%Y} ({n:,} ô)'))
            record_validation(conn, m, o['user'])
            added = True
        return added

    # forecast(): chạy dự báo cuốn chiếu (cần đã huấn luyện mô hình)
    def forecast(self, conn, o):
        if o.get('no_forecast'):
            return
        if not models_ready():
            self.stdout.write(self.style.WARNING('Chưa có mô hình dự báo: chạy "update_data --train" 1 lần.'))
            return
        end = parse_month(o['until']) if o.get('until') else None
        # --targets chỉ áp dụng khi admin chủ động chạy dự báo; sau khi nạp tháng mới luôn dự báo lại tất cả
        targets = o['targets'].upper().split(',') if (o.get('forecast') and o.get('targets')) else None
        n, msg = run_forecast(conn, o['user'], end=end, targets=targets)
        self.stdout.write(self.style.SUCCESS(msg))

    def after_load(self, conn, month, o):
        """Dự báo cuốn chiếu: số thật của tháng vừa nạp -> kiểm định dự báo cũ -> dự báo lại các tháng sau."""
        if o['dry_run'] or o.get('no_forecast'):
            return
        n = record_validation(conn, month, o['user'])
        if n:
            self.stdout.write(f'  Kiểm định {month:%m/%Y}: ghép {n:,} cặp dự báo trước 1 tháng - số thật')
        self.forecast(conn, o)

    # load_one(): nạp 1 tháng (làm sạch + ghi CSDL) và in tóm tắt
    def load_one(self, conn, month, o):
        n, rep = load_month(conn, month, o['csv'], o['win'], o['source'], o['replace'], o['dry_run'], o['user'])
        style = self.style.WARNING if (rep.warnings or rep.ls_source == 'bad') else self.style.SUCCESS
        tag = 'KIỂM TRA (chưa ghi)' if o['dry_run'] else f'Đã nạp {n:,} dòng'
        self.stdout.write(style(f'{tag} | {rep.summary()}'))

    # load_all(): nạp lần lượt mọi tháng còn file (dừng khi hết file, tới tháng --to hoặc admin bấm Dừng)
    def load_all(self, conn, o):
        while True:
            if self.stop_requested(o):
                self.stdout.write(self.style.WARNING('Đã dừng theo yêu cầu của quản trị viên (các tháng đã nạp được giữ nguyên).'))
                return
            with conn.cursor() as cur:
                month = next_month_to_load(cur)
            if o.get('to') and month > parse_month(o['to']):
                self.stdout.write(self.style.SUCCESS(f'Đã nạp đến {parse_month(o["to"]):%m/%Y} như yêu cầu, dừng.'))
                return
            if not C.grid_path(month).exists():
                self.stdout.write(f'Không còn file {C.grid_path(month).name}, dừng.')
                return
            self.load_one(conn, month, {**o, 'csv': None, 'win': None})
            if o['dry_run']:
                return          # chạy thử không ghi gì nên tháng kế tiếp không đổi
            self.after_load(conn, month, o)

    # status(): in trạng thái dữ liệu (--status)
    def status(self, conn):
        with conn.cursor() as cur:
            last = last_month(cur)
            cur.execute('SELECT count(*), count(DISTINCT obs_month) FROM observation')
            n, m = cur.fetchone()
            self.stdout.write(f'observation: {n:,} dòng, {m} tháng, mới nhất {last:%m/%Y}')
            nxt = add_months(last, 1)
            self.stdout.write(f'Tháng tiếp theo cần nạp: {nxt:%m/%Y} '
                              f'(file {C.grid_path(nxt).name}: {"có" if C.grid_path(nxt).exists() else "chưa có"})')
            cur.execute("SELECT to_regclass('month_info') IS NOT NULL")
            if cur.fetchone()[0]:
                cur.execute('SELECT obs_month, ls_source, n_observed, era5_available, loaded_at FROM month_info '
                            'ORDER BY obs_month')
                for r in cur.fetchall():
                    self.stdout.write(f'  {r[0]:%Y-%m}  Landsat={r[1]:5s} quan sát={r[2]:4d}  '
                                      f'ERA5={"có" if r[3] else "CHƯA CÓ"}  nạp lúc {r[4]:%d/%m/%Y %H:%M}')
                cur.execute('SELECT run_at, action, obs_month, status, message FROM ingest_log '
                            'ORDER BY log_id DESC LIMIT 5')
                self.stdout.write('5 lần chạy gần nhất:')
                for r in cur.fetchall():
                    self.stdout.write(f'  {r[0]:%d/%m %H:%M} {r[1]:11s} {r[2] or "":} {r[3]:7s} {(r[4] or "")[:110]}')
