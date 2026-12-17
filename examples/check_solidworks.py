"""Run explicitly on Windows with SolidWorks installed. Creates a fresh test directory."""
import math
import tempfile
from pathlib import Path

from cadai.models import DesignPlan, FeatureSpec
from cadai.solidworks import SolidWorksBuilder, SwConnection
from cadai.validation import validate_solidworks_part


def main():
    plan = DesignPlan(
        part_name="Plate",
        parameters={"envelope_xy": {"x": [-30, 30], "y": [-20, 20]}, "max_height": 8},
        feature_tree=[
            FeatureSpec("Plate", "plate", {"height": 8},
                        {"kind": "rect", "origin": [-30, -20], "width": 60, "height": 40}),
            FeatureSpec("Bore", "hole", {"diameter": 10, "position": [0, 0]}),
        ],
    )
    root = Path("output").resolve()
    root.mkdir(exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sw-check-", dir=root)) / "Plate.SLDPRT"
    conn = SwConnection()
    try:
        builder = SolidWorksBuilder(conn)
        result = builder.build_part(plan, str(path))
        if not result.ok:
            raise RuntimeError(result.failure_reason)
        validation = validate_solidworks_part(builder, builder.model, plan, tolerance_mm=0.05)
        checks = {item["name"]: item for item in validation.checks}
        volume = checks.get("volume_positive", {}).get("value", 0)
        expected = (60 * 40 - math.pi * 5**2) * 8
        if not validation.consistent or not math.isclose(volume, expected, abs_tol=0.1):
            raise RuntimeError(f"Geometry mismatch: {validation.issues}, volume={volume}")
        if not path.stat().st_size:
            raise RuntimeError("Empty SolidWorks part")
        print(f"PASS: {path} ({volume} mm³)")
    finally:
        conn.close_all()


if __name__ == "__main__":
    main()
