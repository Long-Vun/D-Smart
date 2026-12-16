@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   HUAN LUYEN MOI MODEL O DO YOLO26N TU DAU (100 EPOCHS)
echo ============================================================================
python train_parking_slot_model.py --force-train --export-onnx --epochs 100 --imgsz 640 --batch 16
pause

