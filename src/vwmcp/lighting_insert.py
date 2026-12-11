"""Fixture insertion helpers executed inside Vectorworks' Python 3.9."""

import math


_FIXTURE_FIELDS = (
    "Position", "Unit Number", "Channel", "Purpose", "Inst Type", "Wattage",
    "Num Channels", "GDTF Fixture Name", "Symbol Name",
)


def _lighting_layer_objects(layer):
    obj = vs.FInLayer(layer)
    while not _is_nil(obj):
        yield obj
        obj = vs.NextObj(obj)


def _lighting_selection():
    return {h_uuid(obj) for obj in all_objects("((VSEL=TRUE))")}


def _lighting_restore(layer_name, selected):
    vs.DSelectAll()
    _symbol_batch_set_layer(layer_name)
    for uuid in selected:
        obj = vs.GetObjectByUuid(uuid)
        if not _is_nil(obj):
            vs.SetSelect(obj)


def _lighting_batch_objects(layer, existing, symbol):
    """Find the symbols and devices introduced by this single synchronous CAD job."""
    symbols, devices = [], []
    for obj in _lighting_layer_objects(layer):
        if str(obj) in existing:
            continue
        if vs.GetTypeN(obj) == 15 and _str(vs.GetSymName(obj)) == symbol:
            symbols.append(obj)
        elif pio_name(obj) == LD:
            devices.append(obj)
    return symbols, devices


def _lighting_same_coordinate(a, b):
    return math.isclose(a, b, rel_tol=0, abs_tol=0.0001)


def _lighting_location(obj):
    x, y, z = vs.GetSymLoc3D(obj)
    return {"x": x, "y": y, "z": z}


def _lighting_row(obj):
    return dict(ld_row(obj, _FIXTURE_FIELDS), **_lighting_location(obj))


def _lighting_order(devices, points):
    """Match results by XY, since selection order can differ from insertion order."""
    unmatched = [(obj, _lighting_location(obj)) for obj in devices]
    ordered = []
    for x, y in points:
        matches = [i for i, (_, loc) in enumerate(unmatched)
                   if _lighting_same_coordinate(loc["x"], x) and _lighting_same_coordinate(loc["y"], y)]
        if len(matches) != 1:
            raise RuntimeError("Vectorworks did not return one Lighting Device at (%s, %s)" % (x, y))
        ordered.append(unmatched.pop(matches[0])[0])
    return ordered


def insert_lighting_batch(symbol, positions, rotation, layer, class_name, z, fields):
    """Place an exact local fixture symbol and convert it through Spotlight's menu."""
    points = _symbol_batch_points(positions)
    definition = vs.GetObject(symbol)
    if _is_nil(definition) or vs.GetTypeN(definition) != 16 or _str(vs.GetName(definition)) != symbol:
        raise LookupError("No exact symbol definition named %r. Import it before placing fixtures." % symbol)
    _record_handle(definition, "Light Info Record")
    if class_name is not None and class_name not in list_classes():
        raise LookupError("No class named %r" % class_name)

    active = vs.ActLayer()
    if _is_nil(active):
        raise RuntimeError("No active layer to restore")
    previous_layer = _str(vs.GetLName(active))
    target = active if layer is None else vs.GetLayerByName(layer)
    if _is_nil(target) or (layer is not None and _str(vs.GetLName(target)) != layer):
        raise LookupError("No design layer named %r" % layer)
    if vs.GetObjectVariableInt(target, 154) == 2:
        raise ValueError("Lighting Devices require a design layer")
    target_name = _str(vs.GetLName(target))

    existing = {str(obj) for obj in _lighting_layer_objects(target)}
    selected = _lighting_selection()
    try:
        _symbol_batch_set_layer(target_name)
        selected.update(_lighting_selection())
        vs.DSelectAll()
        placed = {}
        for point in points:
            last = vs.LNewObj()
            vs.Symbol(symbol, point, rotation)
            obj = vs.LNewObj()
            if (_is_nil(obj) or str(obj) == str(last) or str(obj) in existing or str(obj) in placed
                    or str(vs.GetLayer(obj)) != str(target) or vs.GetTypeN(obj) != 15
                    or _str(vs.GetSymName(obj)) != symbol):
                raise RuntimeError("Vectorworks did not create an instance of %r" % symbol)
            placed[str(obj)] = obj
        vs.DSelectAll()
        for obj in placed.values():
            vs.SetSelect(obj)

        # Ported approach: upstream found that directly creating a Lighting
        # Device PIO omits the symbol geometry and Light Info Record data.
        vs.DoMenuTextByName("Convert to Instrument", 0)
        symbols, devices = _lighting_batch_objects(target, existing, symbol)
        if symbols or len(devices) != len(points):
            raise RuntimeError("Spotlight converted %d of %d symbols to Lighting Devices" % (len(devices), len(points)))
        ordered = _lighting_order(devices, points)
        rows = []
        for obj, values in zip(ordered, fields):
            if values:
                _write_fields(obj, LD, values)
            if z is not None:
                vs.Move3DObj(obj, 0, 0, z - _lighting_location(obj)["z"])
            rows.append(_lighting_row(obj))
        uuids = {row["uuid"] for row in rows}
        if len(uuids) != len(points) or not all(uuids):
            raise RuntimeError("Vectorworks did not return a unique UUID for each Lighting Device")
        _lighting_restore(previous_layer, selected)
    except Exception as error:
        rollback_errors = []
        try:
            symbols, devices = _lighting_batch_objects(target, existing, symbol)
            for obj in devices + symbols:
                try:
                    vs.DelObject(obj)
                except Exception as cleanup_error:
                    rollback_errors.append(str(cleanup_error))
            if any(_lighting_batch_objects(target, existing, symbol)):
                rollback_errors.append("Vectorworks left one or more batch objects on the design layer")
        except Exception as cleanup_error:
            rollback_errors.append(str(cleanup_error))
        try:
            _lighting_restore(previous_layer, selected)
        except Exception as cleanup_error:
            rollback_errors.append(str(cleanup_error))
        if rollback_errors:
            raise RuntimeError("fixture_rollback_incomplete: %s. Original error: %s"
                               % ("; ".join(rollback_errors), error)) from error
        raise
    return {"document": current_document(), "layer": target_name, "devices": rows}


def verify_lighting_batch(uuids, class_name):
    objects = [handle(uuid) for uuid in uuids]
    if any(pio_name(obj) != LD for obj in objects):
        raise RuntimeError("The batch no longer contains only Lighting Devices")
    if class_name is not None:
        if class_name not in list_classes():
            raise LookupError("No class named %r" % class_name)
        # First regeneration can overwrite a PIO's class, so assign it only
        # after Vectorworks has returned from the creation job.
        for obj in objects:
            vs.SetClass(obj, class_name)
    return [_lighting_row(obj) for obj in objects]
