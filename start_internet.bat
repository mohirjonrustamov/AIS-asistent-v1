@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AIS asistent (internet rejimi)
set AIS_PUBLIC_HOST=vedasistent.uz
set AIS_HTTPS=1
set AIS_PROD=1
set AIS_NO_BROWSER=1
if not exist .venv (
  echo Avval start.bat ni bir marta ishga tushiring.
  pause
  exit /b 1
)
rem --- Tunnel: alohida kichik oynada (administrator kerak emas) ---
if exist "%USERPROFILE%\.cloudflared\cert.pem" (
  start "Cloudflare Tunnel - yopmang" /min cmd /c "tunnel\tunnel_run.bat"
) else (
  echo Tunnel hali ulanmagan: avval tunnel\ulash.bat ni ishga tushiring.
)
call .venv\Scripts\activate.bat
python -m app.run
pause
