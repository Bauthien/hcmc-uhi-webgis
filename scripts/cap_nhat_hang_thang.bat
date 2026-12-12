@echo off
REM cap_nhat_hang_thang.bat - lich cap nhat tu dong 1 lan/thang (Windows Task Scheduler).
REM (Viet khong dau vi CMD doc file .bat theo bang ma cu, chu co dau se bi loi.)
REM Goi dung lenh cua nut "Tu lay du lieu moi tu ve tinh" tren trang quan tri:
REM   GEE -> lam sach -> ghi CSDL -> kiem dinh -> du bao lai.
REM Dang ky lich (chay 1 lan): ngay 16 hang thang luc 09:00 (thang truoc da ket thuc du 15 ngay)
REM   schtasks /Create /TN "WebGIS_CapNhatThang" /SC MONTHLY /D 16 /ST 09:00 /TR "<duong dan file nay>"
REM Xem / chay thu / xoa lich:
REM   schtasks /Query /TN "WebGIS_CapNhatThang"  |  schtasks /Run /TN "WebGIS_CapNhatThang"  |  schtasks /Delete /TN "WebGIS_CapNhatThang"
REM Mat khau CSDL lay tu %APPDATA%\postgresql\pgpass.conf; dang nhap GEE lay tu %USERPROFILE%\.config\earthengine.
REM Nhat ky: logs\cap_nhat_hang_thang.log
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONWARNINGS=ignore
cd /d "%~dp0.."
if not exist logs mkdir logs
echo ===== %date% %time% ===== >> logs\cap_nhat_hang_thang.log
".venv\Scripts\python.exe" manage.py update_data --fetch --user lich_hang_thang >> logs\cap_nhat_hang_thang.log 2>&1
