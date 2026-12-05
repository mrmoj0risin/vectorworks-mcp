"""Exact symbol placement, appended after vwlib inside Vectorworks Python 3.9."""

import math


def _symbol_batch_points(positions):
    if not isinstance(positions, (list, tuple)) or not 1 <= len(positions) <= 100:
        raise ValueError("Expected 1 to 100 XY positions")
    points = []
    for point in positions:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("Each position must contain exactly two coordinates")
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in point):
            raise ValueError("Coordinates must be finite numbers")
        points.append(tuple(point))
    if len(set(points)) != len(points):
        raise ValueError("Positions must be distinct")
    return points


def _symbol_batch_set_layer(name):
    active = vs.ActLayer()
    if _is_nil(active) or _str(vs.GetLName(active)) != name:
        vs.Layer(name)
        active = vs.ActLayer()
    if _is_nil(active) or _str(vs.GetLName(active)) != name:
        raise RuntimeError("Vectorworks did not activate layer %r" % name)


def place_exact_symbol(name, positions, layer):
    """Place and verify a batch. On failure remove only handles created by this batch."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Expected the exact symbol definition name")
    points = _symbol_batch_points(positions)
    definition = vs.GetObject(name)
    if _is_nil(definition) or vs.GetTypeN(definition) != 16 or _str(vs.GetName(definition)) != name:
        raise LookupError("No exact symbol definition named %r" % name)

    previous_layer = vs.ActLayer()
    if _is_nil(previous_layer):
        raise RuntimeError("No active layer to restore")
    previous_name = _str(vs.GetLName(previous_layer))
    if layer is not None and (not isinstance(layer, str) or not layer.strip()):
        raise ValueError("Expected an exact design layer name")
    target = previous_layer if layer is None else vs.GetLayerByName(layer)
    if _is_nil(target) or (layer is not None and _str(vs.GetLName(target)) != layer):
        raise LookupError("No layer named %r" % layer)
    if vs.GetObjectVariableInt(target, 154) == 2:
        raise ValueError("Symbol batch placement requires a design layer")
    target_name = _str(vs.GetLName(target))

    handles, handle_keys, uuids, instances = [], set(), set(), []
    try:
        _symbol_batch_set_layer(target_name)
        for point in points:
            previous = vs.LNewObj()
            try:
                vs.Symbol(name, point, 0)
            finally:
                # This job is serialized. No other CAD call creating objects
                # runs between these reads of the last newly created handle.
                handle = vs.LNewObj()
                key = str(handle)
                created = not _is_nil(handle) and key != str(previous) and key not in handle_keys
                if created:
                    handles.append(handle)
                    handle_keys.add(key)
            if not created or vs.GetTypeN(handle) != 15 or _str(vs.GetSymName(handle)) != name:
                raise RuntimeError("Vectorworks did not create the exact symbol instance")
            actual_layer = vs.GetLayer(handle)
            if _is_nil(actual_layer) or _str(vs.GetLName(actual_layer)) != target_name:
                raise RuntimeError("The symbol instance was created on a different layer")
            actual = vs.GetSymLoc(handle)
            if any(not math.isclose(got, want, rel_tol=0, abs_tol=0.0001)
                   for got, want in zip(actual, point)) or len(actual) != 2:
                raise RuntimeError("The symbol instance location does not match the requested XY")
            uuid = h_uuid(handle)
            if not uuid or uuid in uuids:
                raise RuntimeError("Vectorworks did not return a unique UUID for a new symbol")
            uuids.add(uuid)
            instances.append({"uuid": uuid, "x": actual[0], "y": actual[1]})
        _symbol_batch_set_layer(previous_name)
    except Exception as error:
        rollback_errors = []
        for handle in reversed(handles):
            try:
                vs.DelObject(handle)
            except Exception as cleanup_error:
                rollback_errors.append(str(cleanup_error))
        try:
            _symbol_batch_set_layer(previous_name)
        except Exception as cleanup_error:
            rollback_errors.append(str(cleanup_error))
        if rollback_errors:
            raise RuntimeError(
                "Symbol placement failed and rollback was incomplete: %s. Original error: %s"
                % ("; ".join(rollback_errors), error)
            ) from error
        raise
    return {"name": name, "layer": target_name, "instances": instances}
