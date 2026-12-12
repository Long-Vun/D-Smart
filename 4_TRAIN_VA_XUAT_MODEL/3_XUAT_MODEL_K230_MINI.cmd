@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   XUAT MODEL DANG KMODEL CHO CHIP CANMV K230 MINI (KPU NPU)
echo ============================================================================
python export_k230_kmodel.py
pause

