"""Rebuild only the web models from trusted local weights, without rewriting .pt files."""
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "2_MODELS"


def export():
    import onnx
    from ultralytics import YOLO

    with tempfile.TemporaryDirectory() as tmp:
        outputs = []
        for stem, channels in (("car_fpv_multialt_yolo26n", 5), ("parking_slot_yolo26n_best", 7)):
            pt = Path(tmp) / (stem + ".pt")
            shutil.copyfile(MODELS / "weights" / pt.name, pt)
            output = Path(YOLO(str(pt)).export(format="onnx", imgsz=(384, 640), opset=17,
                                              dynamic=False, simplify=False, device="cpu", batch=1))
            model = onnx.load(output)
            dims = model.graph.output[0].type.tensor_type.shape.dim
            if [d.dim_value for d in dims] != [1, channels, 5040]:
                raise ValueError(f"Unexpected output shape for {stem}")
            for prop in model.metadata_props:
                if prop.key == "description":
                    prop.value = "D-Smart Park " + stem
                elif prop.key == "args":
                    prop.value = "{}"
            onnx.checker.check_model(model)
            onnx.save(model, output)
            outputs.append(output)
        (MODELS / "web").mkdir(exist_ok=True)
        for output in outputs:
            shutil.copyfile(output, MODELS / "web" / output.name)


if __name__ == "__main__":
    export()
