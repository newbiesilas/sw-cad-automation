"""Template fields, sheet notes and native dimensions for linked views."""
import math

from ..errors import BuildError
from .com_layer import get_member as read


def _title_fields(doc, fields):
    doc.EditTemplate()
    try:
        for note in read(read(doc, "GetFirstView"), "GetNotes") or ():
            link = read(note, "PropertyLinkedText")
            for key, text in fields.items():
                if link == f'$PRPSHEET:"{key}"':
                    note.PropertyLinkedText = text
    finally:
        doc.EditSheet()


def _circles(view):
    components = read(view, "GetVisibleComponents") or ()
    if len(components) != 1:
        raise BuildError("原生圆弧尺寸需要单一零件视图")
    for edge in read(view, "GetVisibleEntities2", components[0], 1) or ():
        curve = read(edge, "GetCurve")
        if read(curve, "IsCircle"):
            p = read(curve, "CircleParams")
            if p:
                yield edge, [p[i] * 1000 for i in (0, 1, 2, 6)]


def _dimension(doc, view, circles, spec):
    targets = [spec["circle_mm"]]
    if spec["kind"] == "vertical":
        targets.append(spec["second_circle_mm"])
    edges = []
    for target in targets:
        matches = [e for e, p in circles if math.dist(p, target) < 0.001]
        if len(matches) != 1:
            raise BuildError(f"圆弧 {target} 匹配到 {len(matches)} 条边")
        edges.append(matches[0])
    doc.ActivateView(read(view, "Name"))
    doc.ClearSelection2(True)
    data = read(doc.SelectionManager, "CreateSelectData")
    data.View = view
    for index, edge in enumerate(edges):
        if not edge.Select4(bool(index), data):
            raise BuildError(f"无法选择尺寸边 {targets[index]}")
    x, y = (value / 1000 for value in spec["position_mm"])
    if spec["kind"] == "vertical":
        display = doc.AddVerticalDimension2(x, y, 0.)
        expected = float(spec["value_mm"])
    elif spec["kind"] == "diameter":
        display = doc.AddDiameterDimension2(x, y, 0.)
        expected = target[3] * 2
    elif spec["kind"] == "radius":
        display = doc.AddRadialDimension2(x, y, 0.)
        expected = target[3]
    else:
        raise BuildError("不支持的工程图尺寸类型")
    dim = read(display, "GetDimension2", 0)
    value = read(dim, "SystemValue")
    if value is None or not math.isclose(value * 1000, expected, abs_tol=1e-5):
        raise BuildError(f"尺寸 {target} 回读错误 {value}")
    if read(read(display, "GetAnnotation"), "IsDangling") is not False:
        raise BuildError(f"尺寸 {target} 关联悬空")
    return value * 1000


def annotate(doc, views, spec):
    if spec.get("title_fields"):
        _title_fields(doc, spec["title_fields"])
    cache = {}
    values = []
    for row in spec.get("dimensions", []):
        role = row["view"]
        if role not in cache:
            cache[role] = list(_circles(views[role]))
        values.append(_dimension(doc, views[role], cache[role], row))
    doc.ClearSelection2(True)
    doc.ActivateView("")
    for row in spec.get("notes", []):
        doc.ClearSelection2(True)
        note = doc.InsertNote(row["text"])
        x, y = row["position_mm"]
        if not read(read(note, "GetAnnotation"), "SetPosition2", x / 1000, y / 1000, 0.):
            raise BuildError("无法定位图纸说明")
    doc.ClearSelection2(True)
    if not doc.ForceRebuild3(False):
        raise BuildError("添加标注后工程图重建失败")
    return values
