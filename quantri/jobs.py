# ==========================================================================================
# FILE: quantri/jobs.py   -   CHẠY TÁC VỤ NỀN khi admin bấm nút ở trang quản trị
# Luồng: views.run -> start_job() tạo bản ghi Job -> luồng nền _run() -> call_command('update_data', ...)
# ==========================================================================================
# jobs.py - chạy lệnh update_data trong LUỒNG NỀN khi admin bấm nút.
# Nút bấm và lịch chạy hằng tháng đều gọi cùng 1 lệnh update_data (call_command), nên logic chỉ nằm 1 chỗ.
# Chạy nền vì nạp + dự báo mất khoảng 30 giây, huấn luyện lại vài phút: trang web không bị treo,
# admin xem tiến trình trực tiếp (trang tự hỏi /manage/jobs/<id>/ mỗi 2 giây).
import re
import threading
from datetime import timedelta

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections, connection
from django.utils import timezone

from .models import Job

ANSI = re.compile(r'\x1b\[[0-9;]*m')     # mã màu terminal (ESC[...m), không hiển thị trên web
STALE_AFTER = timedelta(hours=2)      # tác vụ "đang chạy" quá lâu (máy chủ bị tắt giữa chừng) coi như lỗi
_lock = threading.Lock()


class BusyError(Exception):
    pass


# current_job(): tác vụ đang chạy (tác vụ treo quá 2 giờ thì coi là lỗi)
def current_job():
    """Tác vụ đang chạy (nếu có). Chỉ cho chạy 1 tác vụ mỗi lúc để 2 lần cập nhật không ghi chồng lên nhau."""
    for j in Job.objects.filter(status__in=('queued', 'running')):
        if timezone.now() - j.created_at > STALE_AFTER:
            j.status, j.message, j.finished_at = 'error', 'Bị gián đoạn (máy chủ khởi động lại?)', timezone.now()
            j.save(update_fields=['status', 'message', 'finished_at'])
        else:
            return j
    return None


# command_calls(): mỗi loại nút -> tham số tương ứng của lệnh update_data. [SUA] thêm nút mới thì thêm nhánh ở đây
def command_calls(kind, p, username):
    """Đổi loại tác vụ thành (các) lời gọi update_data tương ứng."""
    u = {'user': username}
    if kind == 'fetch':
        return [dict(fetch=True, to=p.get('to'), **u)]
    if kind == 'next':
        return [dict(next=True, **u)]
    if kind == 'all':
        return [dict(all=True, to=p.get('to'), **u)]
    if kind == 'upload':
        return [dict(month=p['month'], csv=p['csv'], win=p.get('win'), source=p.get('source') or None,
                     replace=bool(p.get('replace')), **u)]
    if kind == 'era5':
        return [dict(month=p['month'], era5_only=True, csv=p.get('csv'), **u)]
    if kind == 'forecast':
        return [dict(forecast=True, until=p.get('until'), targets=p.get('targets'), **u)]
    if kind == 'train':
        return [dict(train=True, **u), dict(forecast=True, **u)]
    if kind == 'reset':
        return [dict(reset_after='2025-12', yes=True, **u)]
    raise ValueError(kind)


class _Writer:
    """Nhận từng dòng lệnh in ra và lưu vào Job.output để trang quản trị hiển thị."""
    def __init__(self, job):
        self.job = job

    def write(self, s):
        if s:
            s = ANSI.sub('', s)
            self.job.output += s
            last = [x for x in s.strip().splitlines() if x.strip()]
            if last:
                self.job.message = last[-1][:500]
            self.job.save(update_fields=['output', 'message'])

    def flush(self):
        pass


# _run(): chạy trong luồng nền - đổi trạng thái, gọi lệnh, lưu kết quả/lỗi
def _run(job_id):
    close_old_connections()
    job = Job.objects.get(pk=job_id)
    job.status, job.started_at = 'running', timezone.now()
    job.save(update_fields=['status', 'started_at'])
    w = _Writer(job)
    try:
        for kw in command_calls(job.kind, job.params, job.created_by.username if job.created_by else 'web'):
            call_command('update_data', stdout=w, stderr=w, no_color=True, job_id=job.id, **kw)
        job.refresh_from_db(fields=['cancel_requested'])
        job.status = 'stopped' if job.cancel_requested else 'ok'
    except CommandError as e:
        job.status, job.message = 'error', ANSI.sub('', str(e))
        job.output += f'\nLỖI: {e}\n'
    except Exception as e:                      # lỗi ngoài dự kiến: vẫn lưu lại để xem
        job.status, job.message = 'error', f'{type(e).__name__}: {e}'
        job.output += f'\nLỖI: {type(e).__name__}: {e}\n'
    finally:
        job.finished_at = timezone.now()
        job.save()
        connection.close()                      # luồng nền tự mở kết nối CSDL riêng, phải đóng


# start_job(): tạo Job rồi khởi động luồng nền (khóa _lock để không tạo 2 tác vụ cùng lúc)
def start_job(kind, params, user):
    with _lock:
        busy = current_job()
        if busy:
            raise BusyError(f'Đang chạy tác vụ #{busy.id} ({busy.get_kind_display()}), hãy chờ xong.')
        job = Job.objects.create(kind=kind, params=params, created_by=user)
    threading.Thread(target=_run, args=(job.id,), daemon=True, name=f'job-{job.id}').start()
    return job


# run_dry(): chạy thử (--dry-run) để kiểm tra file CSV, trả về (thành công?, nội dung in ra)
def run_dry(month, csv, win, source, replace, username):
    """Kiểm tra file (không ghi CSDL) - chạy ngay, khoảng 1 giây."""
    w = type('W', (), {'buf': '', 'write': lambda self, s: setattr(self, 'buf', self.buf + s), 'flush': lambda self: None})()
    try:
        call_command('update_data', month=month, csv=csv, win=win, source=source or None, replace=replace,
                     dry_run=True, user=username, stdout=w, stderr=w, no_color=True)
        return True, ANSI.sub('', w.buf).strip()
    except CommandError as e:
        return False, str(e)
