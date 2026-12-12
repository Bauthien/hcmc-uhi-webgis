# Tạo 2 nhóm quyền khi chạy "python manage.py migrate"
from django.db import migrations

GROUPS = ['Quản trị viên', 'Người xem']


def create_groups(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    for g in GROUPS:
        Group.objects.get_or_create(name=g)


def remove_groups(apps, schema_editor):
    apps.get_model('auth', 'Group').objects.filter(name__in=GROUPS).delete()


class Migration(migrations.Migration):
    dependencies = [('quantri', '0001_initial'), ('auth', '0012_alter_user_first_name_max_length')]
    operations = [migrations.RunPython(create_groups, remove_groups)]
