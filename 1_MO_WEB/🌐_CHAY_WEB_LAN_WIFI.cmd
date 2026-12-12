@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   D-SMART-PARK-WEB - KHOI DONG CHIA SE CHO CAC MAY VA DIEN THOAI (LAN/WIFI)
echo   Dia chi mo tren may: http://127.0.0.1:8000 hoac IP mang LAN
echo ============================================================================
python d_smart_park_web_server.py --host 0.0.0.0 --port 8000
if errorlevel 1 pause

