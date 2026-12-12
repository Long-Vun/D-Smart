@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   XUAT MODEL YOLO SANG DINH DANG ONNX CHO PC VA EMBEDDED
echo ============================================================================
python yolo_onnx_exporter.py
pause

