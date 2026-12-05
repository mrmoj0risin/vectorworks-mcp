"""Geometry readers based on upstream Vectorworks MCP PR #3.

This source is appended after vwlib.py and runs in Vectorworks Python 3.9.
"""

import math
import os


def _point(point, digits):
    return [round(point[0], digits), round(point[1], digits)]


def _limited_text(value):
    text = _str(value)
    return {"text": text[:4096], "text_truncated": len(text) > 4096}


def _geometry(handle, type_code, digits, vertex_count):
    if type_code == 2:
        return {"points": [_point(vs.GetSegPt1(handle), digits),
                           _point(vs.GetSegPt2(handle), digits)]}
    if type_code in (5, 21):
        points, types, radii = [], [], []
        for index in range(1, vertex_count + 1):
            if type_code == 5:
                point = vs.GetPolyPt(handle, index)
            else:
                point, kind, radius = vs.GetPolylineVertex(handle, index)
                types.append(kind)
                radii.append(round(radius, digits))
            points.append(_point(point, digits))
        data = {"points": points}
        is_closed = getattr(vs, "IsPolyClosed", None)
        if is_closed is not None:
            data["closed"] = bool(is_closed(handle))
        if any(types):
            data.update(vertex_types=types, arc_radii=radii)
        return data
    if type_code == 6:
        center = vs.HCenter(handle)
        start_point, end_point = vs.GetSegPt1(handle), vs.GetSegPt2(handle)
        start, sweep = vs.GetArc(handle)
        return {
            "center": _point(center, digits),
            "radius_at_start": round(math.hypot(start_point[0] - center[0], start_point[1] - center[1]), digits),
            "start_angle": round(start, 6),
            "sweep": round(sweep, 6),
            "points": [_point(start_point, digits), _point(end_point, digits)],
        }
    if type_code == 10:
        origin, angle, mirrored = vs.GetTextOrientation(handle)
        return dict(_limited_text(vs.GetText(handle)), origin=_point(origin, digits),
                    angle=round(angle, 6), mirrored=bool(mirrored))
    if type_code == 63:
        return dict(_limited_text(vs.GetDimText(handle)), center=_point(vs.HCenter(handle), digits))
    (x1, y1), (x2, y2) = vs.GetBBox(handle)
    return {"geometry": "view_bounds",
            "bbox_view": [_point((min(x1, x2), min(y1, y2)), digits),
                          _point((max(x1, x2), max(y1, y2)), digits)]}


def _hex_color(value):
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        return "#%02x%02x%02x" % tuple(int(channel) >> 8 for channel in value[:3])
    return None


def _attributes(handle):
    return {
        "fill": {
            "pattern": vs.GetFPat(handle),
            "back": _hex_color(vs.GetFillBack(handle)),
            "fore": _hex_color(vs.GetFillFore(handle)),
            "by_class": {"pattern": bool(vs.IsFPatByClass(handle)),
                         "color": bool(vs.IsFillColorByClass(handle))},
        },
        "pen": {
            "color": _hex_color(vs.GetPenFore(handle)),
            "weight": vs.GetLW(handle),
            "style": vs.GetLSN(handle),
            "by_class": {"color": bool(vs.IsPenColorByClass(handle)),
                         "weight": bool(vs.IsLWByClass(handle)),
                         "style": bool(vs.IsLSByClass(handle))},
        },
    }


def export_geometry(layer, classes, limit, digits, attributes, expected_document):
    document = current_document()
    if expected_document is not None and (
        not document or not os.path.isabs(document)
        or os.path.realpath(document) != expected_document
    ):
        raise RuntimeError("wrong_document: active document changed before the geometry read")
    layer_handle = vs.ActLayer() if layer is None else vs.GetLayerByName(layer)
    if _is_nil(layer_handle):
        raise LookupError("no layer named %r" % layer)

    wanted = set(classes or [])
    objects = []
    stack = [(vs.FInLayer(layer_handle), None)]
    visited = set()
    remaining_vertices = 20000
    reason = None
    while stack:
        handle, group = stack.pop()
        if _is_nil(handle):
            continue
        if len(objects) >= limit:
            reason = "object_limit"
            break
        if len(visited) >= 25000:
            reason = "scan_limit"
            break
        key = str(handle)
        if key in visited:
            raise RuntimeError("Vectorworks returned the same handle twice during layer traversal")
        visited.add(key)
        stack.append((vs.NextObj(handle), group))
        type_code = vs.GetTypeN(handle)
        if type_code == 11:
            stack.append((vs.FInGroup(handle), h_uuid(handle)))
            continue
        object_class = _str(vs.GetClass(handle))
        if wanted and object_class not in wanted:
            continue
        item = {"uuid": h_uuid(handle), "type": TYPE_NAMES.get(type_code, "Type %d" % type_code),
                "type_code": type_code, "class": object_class}
        if group is not None:
            item["group"] = group
        if type_code == 86:
            item["plugin"] = pio_name(handle)
        vertex_count = vs.GetVertNum(handle) if type_code in (5, 21) else 0
        if vertex_count > remaining_vertices:
            reason = "vertex_limit"
            break
        remaining_vertices -= vertex_count
        item.update(_geometry(handle, type_code, digits, vertex_count))
        if attributes:
            item["attrs"] = _attributes(handle)
        objects.append(item)
    return {
        "document": document,
        "layer": _str(vs.GetLName(layer_handle)),
        "objects": objects,
        "truncated": reason is not None,
        "truncated_reason": reason,
    }
