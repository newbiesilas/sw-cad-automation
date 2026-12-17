"""Opt-in SolidWorks regression for the fork example. Never edit an existing part."""
import argparse
import json
import math
import tempfile
from pathlib import Path

from cadai import run_request
from cadai.solidworks import SwConnection
from cadai.solidworks.com_layer import byref_int, get_member as read
from cadai.solidworks.features import iter_bodies

HERE = Path(__file__).resolve().parent


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def verify_faces(faces, chamfer=False):
    """Surface data in SI units, face boxes in mm. Specific to fork_drawing.json."""
    def near(a, b):
        return math.isclose(a, b, abs_tol=0.001)

    vertical, walls, cones = [], [], []
    for kind, params, box in faces:
        x, y, z, radius = (params[i] * 1000 for i in (0, 1, 2, 6))
        if kind == "Cone":
            if (near(x, 90) and near(y, 0) and near(box[2], 31.5) and near(box[5], 32)
                    and near(math.degrees(params[7]), 45) and near(box[3] - box[0], 17)):
                cones.append(box)
        elif abs(params[5]) > .999999:
            vertical.append((x, y, radius, box))
        elif abs(params[4]) > .999999 and near(x, 90) and near(z, 22) and near(radius, 2.5):
            walls.append(box)
    radii = {round(r, 3) for x, y, r, _ in vertical if near(x, 0) and near(y, 0)}
    require(radii == {36, 42, 50, 54}, f"Fork arcs: {radii}")
    rounds = [box for x, _, r, box in vertical if near(r, 3) and near(x, 6)]
    require(len(rounds) == 8, "Expected eight R3 fillets")
    for r, lo, hi in [(14.5, 0, 13), (12, 13, 32), (8, 0, 31.5 if chamfer else 32)]:
        require(any(near(x, 90) and near(y, 0) and near(rad, r)
                    and near(box[2], lo) and near(box[5], hi)
                    for x, y, rad, box in vertical), f"Missing boss/bore surface R{r}")
    require(any(near(b[1], -12) and b[4] < 0 for b in walls)
            and any(near(b[4], 12) and b[1] > 0 for b in walls), "Incomplete cross hole")
    require(len(cones) == int(chamfer), "Unexpected bore chamfer")


def measure(model, chamfer):
    bodies = list(iter_bodies(model))
    require(len(bodies) == 1, "Expected a single body")
    faces = []
    for face in read(bodies[0], "GetFaces"):
        surface = read(face, "GetSurface")
        for kind in ("Cylinder", "Cone"):
            if read(surface, "Is" + kind):
                faces.append((kind, list(read(surface, kind + "Params")),
                              [x * 1000 for x in read(face, "GetBox")]))
    verify_faces(faces, chamfer)
    return faces


def dimensions(views):
    values = []
    for view in views:
        for display in read(view, "GetDisplayDimensions") or []:
            require(read(read(display, "GetAnnotation"), "IsDangling") is False,
                    "Dangling dimension")
            value = read(read(display, "GetDimension2", 0), "SystemValue")
            values.append(round(value * 1000, 4))
    return sorted(values)


def check_link(conn, drawing, part):
    doc = conn.sw.OpenDoc6(str(drawing), 3, 1, "", byref_int(), byref_int())
    require(Path(read(doc, "GetPathName") or "").resolve() == drawing, "Drawing not found")
    conn._owned.append(doc)
    views = read(read(doc, "GetCurrentSheet"), "GetViews")
    require(len(views) == 4, "Expected four views")
    for view in views:
        model = read(view, "ReferencedDocument")
        require(Path(read(model, "GetPathName") or "").resolve() == part, "Wrong reference")
    evidence = {"faces": measure(model, False), "before_mm": dimensions(views)}
    require(evidence["before_mm"] == [13, 16, 24, 29, 32, 36], "Unexpected dimensions")
    feature = read(model, "FirstFeature")
    depth = None
    while feature is not None and depth is None:
        depth = read(model, "Parameter", "boss_TOP_DEPTH@" + read(feature, "Name"))
        feature = read(feature, "GetNextFeature")
    require(depth is not None, "Missing named upper boss depth")
    original = depth.SystemValue
    try:
        depth.SystemValue = original + .002
        require(model.ForceRebuild3(False) and doc.ForceRebuild3(False), "Change failed")
        evidence["changed_mm"] = dimensions(views)
    finally:
        depth.SystemValue = original
        require(model.ForceRebuild3(False) and doc.ForceRebuild3(False), "Restore failed")
    evidence["restored_mm"] = dimensions(views)
    require(evidence["changed_mm"] == [13, 16, 24, 29, 34, 36], "Height did not update")
    require(evidence["restored_mm"] == evidence["before_mm"], "Dimensions did not restore")
    return evidence


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chamfer", action="store_true", help="Separate experimental C0.5 part")
    chamfer = parser.parse_args().chamfer
    root = Path("output").resolve()
    root.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="fork-", dir=root))
    req = json.loads((HERE / "fork_request.json").read_text("utf8"))
    data = json.loads((HERE / "fork_drawing.json").read_text("utf8"))
    if chamfer:
        data["features"].append({"name": "test_C05", "kind": "chamfer", "params": {
            "distance": .5, "angle_deg": 45, "edges": [{"circle": [90, 0, 32, 16]}]}})
    req["input"] = {"type": "json", "data": data}
    req["requirements"].update(output_dir=str(out), autocad=False,
                               part_name=out.name + ("_C05" if chamfer else ""))
    req["requirements"]["solidworks"]["linked_drawing"] = not chamfer
    report = run_request(req)
    require(report.status == "ok", f"CAD failed, see {out}: {report.failure_reason}")
    part = Path(report.stages[0].artifacts["part"]).resolve()
    with SwConnection() as conn:
        if chamfer:
            evidence = {"faces": measure(conn.open_part(part), True)}
        else:
            drawing = Path(report.stages[1].artifacts["drawing"]).resolve()
            evidence = check_link(conn, drawing, part)
    (out / "verification.json").write_text(json.dumps(evidence, indent=2), encoding="utf8")
    print(f"PASS: {out}")


if __name__ == "__main__":
    main()
