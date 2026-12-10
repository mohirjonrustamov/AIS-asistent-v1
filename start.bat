@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AIS asistent
where py >nul 2>nul
if errorlevel 1 (
  echo Python topilmadi. python.org dan Python 3.12 ni o'rnating va "Add python.exe to PATH" belgisini qo'ying.
  pause
  exit /b 1
)
if not exist .venv (
  echo Birinchi ishga tushirish: kutubxonalar o'rnatilmoqda, 1-3 daqiqa...
  py -3 -m venv .venv
  call .venv\Scripts\activate.bat
  python -m pip install --upgrade pip -q
  pip install -r requirements.txt -q
) else (
  call .venv\Scripts\activate.bat
)
set AIS_PUBLIC_HOST=vedasistent.uz
rem Tunnel ulangan bo'lsa sayt internetga ochiq: xavfsiz cookie (HTTPS), HSTS, ishlab chiqarish rejimi
if exist "%USERPROFILE%\.cloudflared\cert.pem" (
  set AIS_HTTPS=1
  set AIS_PROD=1
)
rem Internet (vedasistent.uz) uchun tunnel — alohida kichik oynada
if exist "%USERPROFILE%\.cloudflared\cert.pem" if exist "tunnel\tunnel_run.bat" (
  tasklist /FI "IMAGENAME eq cloudflared.exe" | find /I "cloudflared.exe" >nul || start "Cloudflare Tunnel - yopmang" /min cmd /c "tunnel\tunnel_run.bat"
)
python -m app.run
pause
