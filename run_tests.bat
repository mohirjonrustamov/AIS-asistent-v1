@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AIS asistent - testlar
if not exist .venv (
  echo Avval start.bat ni bir marta ishga tushiring.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python -c "import pytest" 2>nul || pip install -q -r requirements-dev.txt
echo.
echo Testlar ishlayapti (haqiqiy bazaga tegmaydi)...
echo.
python -m pytest -q tests
echo.
if errorlevel 1 (echo  XATO BOR - natijani Claude'ga yuboring) else (echo  HAMMASI TO'G'RI)
pause
