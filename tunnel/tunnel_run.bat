@echo off
cd /d "%~dp0"
:loop
for /f "usebackq delims=" %%t in (`cloudflared.exe tunnel token ais-asistent`) do set "TUNNEL_TOKEN=%%t"
cloudflared.exe tunnel --no-autoupdate run
set "TUNNEL_TOKEN="
echo Tunnel uzildi, 10 soniyadan keyin qayta ulanadi...
timeout /t 10 >nul
goto loop
