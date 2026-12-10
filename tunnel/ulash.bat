@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AIS asistent - tunnelni ulash (administrator kerak emas)
echo.
echo === 1/2  Cloudflare'ga ruxsat ===
echo Brauzer ochiladi: vedasistent.uz ni tanlang va "Authorize" ni bosing.
echo.
if not exist "%USERPROFILE%\.cloudflared\cert.pem" (
  cloudflared.exe tunnel login
)
if not exist "%USERPROFILE%\.cloudflared\cert.pem" (
  echo Ruxsat berilmadi. Qaytadan urinib ko'ring.
  pause
  exit /b 1
)
cloudflared.exe tunnel token ais-asistent >nul 2>&1
if errorlevel 1 (
  echo Tunnel topilmadi yoki ruxsat yo'q - menga yozing.
  pause
  exit /b 1
)
echo.
echo === 2/2  Kompyuter yonganda avtomatik ishga tushirish ===
set "SU=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
(
  echo @echo off
  echo start "" /min "%~dp0..\start_internet.bat"
) > "%SU%\AIS-asistent.bat"
echo Qo'shildi: %SU%\AIS-asistent.bat
echo.
echo TAYYOR. Endi start_internet.bat ni ishga tushiring.
echo.
pause
