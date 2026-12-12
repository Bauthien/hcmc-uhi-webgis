# FILE: create_account.py - tạo tài khoản từ dòng lệnh (vd tạo admin đầu tiên)
# create_account.py - tạo tài khoản từ dòng lệnh (dùng để tạo quản trị viên đầu tiên).
#   python manage.py create_account admin --role admin
#   python manage.py create_account khach --role viewer
# Mật khẩu được hỏi khi chạy (không ghi ra màn hình), hoặc đặt bằng --password.
import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from quantri.roles import GROUP_ADMIN, GROUP_VIEWER, set_role


class Command(BaseCommand):
    help = 'Tạo (hoặc cập nhật) tài khoản Quản trị viên / Người xem'

    def add_arguments(self, p):
        p.add_argument('username')
        p.add_argument('--role', choices=['admin', 'viewer'], default='viewer')
        p.add_argument('--password')
        p.add_argument('--name', default='')
        p.add_argument('--allow-weak', action='store_true',
                       help='bỏ qua kiểm tra độ mạnh mật khẩu (chỉ dùng cho máy demo, đổi lại trước khi triển khai thật)')

    def handle(self, *a, **o):
        User = get_user_model()
        pw = o['password'] or getpass.getpass('Mật khẩu: ')
        u = User.objects.filter(username=o['username']).first() or User(username=o['username'])
        try:
            validate_password(pw, u)
        except ValidationError as e:
            if not o['allow_weak']:
                raise CommandError(' '.join(e.messages) + ' (thêm --allow-weak nếu chỉ dùng để demo)')
            self.stdout.write(self.style.WARNING('CẢNH BÁO: mật khẩu yếu, chỉ dùng trên máy demo.'))
        new = u.pk is None
        u.set_password(pw)
        u.first_name = o['name'] or u.first_name
        u.is_active = True
        u.save()
        role = GROUP_ADMIN if o['role'] == 'admin' else GROUP_VIEWER
        set_role(u, role)
        self.stdout.write(self.style.SUCCESS(f'{"Đã tạo" if new else "Đã cập nhật"} {u.username} ({role})'))
