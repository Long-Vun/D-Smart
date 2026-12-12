@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   KIEM TRA TINH TOAN VEN VA CHAY TEST SUITE DUAL YOLO26N
echo ============================================================================
python verify_preserved.py
if errorlevel 1 (
    echo [LOI] Tinh toan ven cua 7 file goc khong khop!
    pause
    exit /b 1
)
echo.
echo [1/2] Chay 29 unit test pipeline (xe, o do, hinh hoc, validator)...
python -m unittest tests/test_dual.py
if errorlevel 1 (
    echo [LOI] Test pipeline that bai!
    pause
    exit /b 1
)
echo.
echo [2/2] Chay 11 integration test Web va Stream...
python -m unittest tests/test_web_integration.py
if errorlevel 1 (
    echo [LOI] Test web integration that bai!
    pause
    exit /b 1
)
echo.
echo ============================================================================
echo   [THANH CONG] TAT CA 40/40 UNIT TESTS VA KIEM DINH INTEGRITY DEU PASS 100%%!
echo ============================================================================
pause

