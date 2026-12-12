import hashlib
import json
from pathlib import Path

_here = Path(__file__).resolve().parent
_cands = [_here, _here.parent, _here.parent.parent]
ROOT = next((c for c in _cands if (c / "preservation_manifest.json").exists() and ((c / "weights").exists() or (c / "2_MODELS").exists())), _here)


def _find_file(root: Path, name: str) -> Path:
    direct = root / name
    if direct.is_file():
        return direct
    # Search in divided modular folders
    subdirs = [
        "3_CODE_THUAT_TOAN",
        "4_TRAIN_VA_XUAT_MODEL",
        "5_DATASETS",
        "2_MODELS",
        "6_KIEM_THU_TESTS",
        "1_MO_WEB",
        "2_MODELS/weights",
        "weights",
    ]
    for sub in subdirs:
        cand = root / sub / name
        if cand.is_file():
            return cand
        cand_base = root / sub / Path(name).name
        if cand_base.is_file():
            return cand_base
        cand_parent = root.parent / sub / Path(name).name
        if cand_parent.is_file():
            return cand_parent
    matches = list(root.rglob(Path(name).name))
    if matches:
        return matches[0]
    matches_p = list(root.parent.rglob(Path(name).name))
    if matches_p:
        return matches_p[0]
    raise FileNotFoundError(f"Cannot find preserved file: {name}")


def verify(root=None):
    if root is None:
        root = ROOT
    root = Path(root)
    if not (root / "preservation_manifest.json").exists():
        for c in _cands:
            if (c / "preservation_manifest.json").exists():
                root = c
                break
    manifest = json.loads((root / "preservation_manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["original_files"].items():
        file_path = _find_file(root, name)
        actual = hashlib.sha256(file_path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Original parking source changed: {name} ({file_path})")
    car_model_path = _find_file(root, manifest["car_model"]["path"])
    if hashlib.sha256(car_model_path.read_bytes()).hexdigest() != manifest["car_model"]["sha256"]:
        raise ValueError(f"Car weights changed: {car_model_path}")
    return manifest


if __name__ == "__main__":
    try:
        m = verify()
        print("OK: All 7 uploaded parking files unchanged; original car weight SHA256 matches.")
        print("No slot .pt was present in the uploaded ZIP. Configure your existing slot model separately.")
    except Exception as e:
        print("FAILED:", e)
        raise SystemExit(1)
