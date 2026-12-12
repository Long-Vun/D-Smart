@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   HUAN LUYEN MODEL O DO YOLO26N (FPV PARKING SLOT)
echo ============================================================================
python train_parking_slot_model.py
pause

