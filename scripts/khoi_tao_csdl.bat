@echo off
REM khoi_tao_csdl.bat - dung lai CSDL tu dau theo dung mo hinh cua do an:
REM   lich su co dinh 01/2020-12/2025 + 2026 de admin cap nhat + du bao tu dong den 12/2027.
REM (Viet khong dau vi CMD doc file .bat theo bang ma cu, chu co dau se bi loi.)
REM Dung khi cai tren may moi hoac muon lam lai sach. KHONG can chay khi dang dung binh thuong.
REM Truoc khi chay: tao database (mac dinh env_hcm, Encoding UTF8) co PostGIS trong pgAdmin,
REM va dat mat khau: set PGPASSWORD=... (hoac khai bao trong %APPDATA%\postgresql\pgpass.conf).
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONWARNINGS=ignore
cd /d "%~dp0.."
if "%DB_NAME%"=="" set DB_NAME=env_hcm
set PY=.venv\Scripts\python.exe

echo [1/6] Nap du lieu goc (dashboard_data) vao %DB_NAME% ...
%PY% postgres\load_to_postgres.py --db %DB_NAME% --data dashboard_data || goto :err
echo [2/6] Tao bang tai khoan, phan quyen, tac vu ...
%PY% manage.py migrate || goto :err
echo [3/6] Dien bien phu AER_AI, RH, WIND cho mo hinh ...
%PY% manage.py update_data --backfill-extra --user khoi_tao || goto :err
echo [4/6] Huan luyen mo hinh (chi khi chua co models\forecast) ...
if not exist models\forecast\PRECIP_h4.ubj ( %PY% manage.py update_data --train --user khoi_tao || goto :err )
echo [5/6] Dua ve lich su 2020-2025 va du bao 01/2026-12/2027 ...
%PY% manage.py update_data --reset-after 2025-12 --yes --user khoi_tao || goto :err
echo [6/6] Kiem tra toan bo he thong ...
%PY% manage.py check_api 2>nul | findstr /C:"tra"
echo.
echo Xong. Tao tai khoan quan tri:  %PY% manage.py create_account admin --role admin
echo Chay web:                     %PY% manage.py runserver
goto :eof
:err
echo LOI o buoc tren - xem thong bao phia tren.
exit /b 1
