@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   D-SMART-PARK-WEB - KHOI DONG SERVER REVIEW DONG THOI XE VA O DO (LOCAL + LAN K230)
echo   Mo trinh duyet tai: http://127.0.0.1:8000 (hoac ket noi K230 qua IP Wi-Fi LAN)
echo ============================================================================
python d_smart_park_web_server.py --host 0.0.0.0 --port 8000 --no-tunnel
if errorlevel 1 pause

