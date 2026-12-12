@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   D-SMART-PARK-WEB - KHOI DONG SERVER CONG KHAI QUA INTERNET (CLOUDFLARE/SSH)
echo ============================================================================
python d_smart_park_web_server.py --host 0.0.0.0 --port 8000 --public
if errorlevel 1 pause

