"""Select existing slot weights without copying, modifying or training them."""
import json
import os
import tempfile
from pathlib import Path
from vehicle_detector import CAR_SHA256, file_sha256

ROOT = Path(__file__).resolve().parent


def validate_selected_slot_weight(path_str: str) -> str:
    resolved = Path(path_str).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f'Khong tim thay file weight o do: {resolved}')
    digest = file_sha256(resolved)
    if digest == CAR_SHA256:
        raise ValueError(
            'Ban dang chon nham weight XE (car-baseline-85cc33d3868c.pt, 1 lop {0: car}) '
            'cho nhanh O DO! Hay chon file best.pt 3 lop {0: corner, 1: horizontal_line, 2: vertical_line} '
            '(vi du: C:\\Users\\NITRO V15\\runs\\detect\\runs\\fpv_parking_yolo26n\\exp-3\\weights\\best.pt) '
            'hoac chon muc 2 (geometry).'
        )
    return str(resolved)


def _atomic_write_json(target_path: Path, data: dict) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target_path.parent, prefix='dual-config-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, target_path)
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()


def _load_or_init_dual_config() -> dict:
    for cand in (
        ROOT / 'dual_config.json',
        ROOT.parent / '1_MO_WEB' / 'dual_config.json',
        ROOT.parent / 'dual_config.json',
    ):
        if cand.is_file():
            return json.loads(cand.read_text(encoding='utf-8-sig'))
    return {
        'slot_mode': 'yolo',
        'slot_weights': '../2_MODELS/weights/parking_slot_yolo26n_best.pt',
        'slot_conf': 0.30,
        'car_weights': '../2_MODELS/weights/car-baseline-85cc33d3868c.pt',
        'car_conf': 0.35,
        'car_imgsz': 640,
        'device': '0',
    }


def main():
    cfg = _load_or_init_dual_config()
    print('1 = Dung model o do corner/line .pt da co')
    print('2 = Chi dung thuat toan hinh hoc goc/vach goc (KHONG co YOLO o do)')
    mode = input('Chon 1 hoac 2 [1]: ').strip() or '1'
    if mode == '1':
        import tkinter as tk
        from tkinter import filedialog
        ui = tk.Tk()
        ui.withdraw()
        try:
            path = filedialog.askopenfilename(
                title='Chon best.pt cua o do: corner/horizontal_line/vertical_line',
                filetypes=[('PyTorch weights', '*.pt')],
            )
        finally:
            ui.destroy()
        if not path:
            print('Da huy. Cau hinh khong doi.')
            return
        cfg['slot_mode'] = 'yolo'
        cfg['slot_weights'] = validate_selected_slot_weight(path)
    elif mode == '2':
        cfg['slot_mode'] = 'geometry'
        cfg['slot_weights'] = None
    else:
        raise ValueError('Chi chon 1 hoac 2')
    _atomic_write_json(ROOT / 'dual_config.json', cfg)
    web_dir = ROOT.parent / '1_MO_WEB'
    if web_dir.is_dir() and web_dir.resolve() != ROOT.resolve():
        _atomic_write_json(web_dir / 'dual_config.json', cfg)
    print('Da luu. Chay 2_KIEM_TRA_MODEL.cmd truoc khi review.')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print('FAILED:', e)
        raise SystemExit(1)
