"""Interlocked pairs: two profiles packed as one rectangle.

Configure pairs in the project configuration as
``"interlocked_pairs": [["FirstBody", "SecondBody"], ...]``. The profile
exporter turns the second profile 180 degrees in its own plane and slides it
against the first until they are ``part_gap_mm`` apart, choosing the offset
with the smallest combined bounding rectangle (for example two right-triangle
supports, hypotenuse to hypotenuse). The packers then place that rectangle as
one item and expand it back into the two bodies, each keeping its own profile,
DXF and part ID.

The fit is stored on the first body's manifest record under ``interlock``:
pair size, the first profile's offset inside the pair rectangle, and the
second profile's offset and relative rotation. The second body's record names
its partner. Layout placements of a first body keep the pair rectangle under
``interlock_group`` so later search steps can collapse and re-expand the pair.
"""

from pack_laser_rectangles import ceil_mm


def seconds(records):
    """Map each pair's second body to its first body."""
    return {name: r['interlock']['partner'] for name, r in records.items()
            if (r.get('interlock') or {}).get('role') == 'second'}


def firsts(records):
    return {name: r['interlock'] for name, r in records.items()
            if (r.get('interlock') or {}).get('role') == 'first'}


def packing_dims(records, name):
    """Packing width and height for a body; a pair's first body uses the pair."""
    fit = (records[name].get('interlock') or {})
    if fit.get('role') == 'first':
        return ceil_mm(fit['pair_width_mm']), ceil_mm(fit['pair_height_mm'])
    return ceil_mm(records[name]['width_mm']), ceil_mm(records[name]['height_mm'])


def collapse(placement):
    """Pair rectangle placement for a first body's expanded placement."""
    group = placement.get('interlock_group')
    if not group:
        return placement
    return dict(group, body_name=placement['body_name'])


def expand(placement, records):
    """Turn one pair-rectangle placement into placements for both bodies."""
    name = placement['body_name']
    fit = (records[name].get('interlock') or {})
    if fit.get('role') != 'first':
        return [placement]
    partner = fit['partner']
    turn = int(placement['rotation_deg'])
    if turn not in (0, 90):
        raise ValueError(f'Pair rectangle rotation must be 0 or 90: {name}')
    pair_height = ceil_mm(fit['pair_height_mm'])
    out = []
    for body, (dx, dy), relative in ((name, fit['offset_mm'], 0),
                                     (partner, fit['partner_offset_mm'],
                                      fit['partner_rotation_deg'])):
        w = ceil_mm(records[body]['width_mm'])
        h = ceil_mm(records[body]['height_mm'])
        if turn == 0:
            x, y = placement['x_mm'] + dx, placement['y_mm'] + dy
        else:
            # Rotation by 90 degrees about the pair origin, shifted to positive bounds.
            x = placement['x_mm'] + pair_height - dy - h
            y = placement['y_mm'] + dx
            w, h = h, w
        out.append({'body_name': body, 'x_mm': x, 'y_mm': y,
                    'width_mm': w, 'height_mm': h,
                    'rotation_deg': (turn + relative) % 360})
    out[0]['interlock_group'] = {key: placement[key] for key in
                                 ('x_mm', 'y_mm', 'width_mm', 'height_mm', 'rotation_deg')}
    return out


def fit(profile_a, profile_b, gap):
    """FreeCAD: place profile_b, turned 180 degrees, as tightly as possible against profile_a.

    Both profiles are planar compounds of wires in the XY plane. Returns the
    pair size and both offsets (bounding-box minimums inside the pair).
    """
    import FreeCAD as App

    a = profile_a.copy()
    b = profile_b.copy()
    b.rotate(b.BoundBox.Center, App.Vector(0, 0, 1), 180)
    ba = a.BoundBox
    lengths = (ba.XLength, ba.YLength)
    u = 0 if lengths[0] >= lengths[1] else 1
    v = 1 - u

    def lo(box, i): return (box.XMin, box.YMin)[i]
    def hi(box, i): return (box.XMax, box.YMax)[i]

    best = None
    for side in (1, -1):  # start with b beyond a's high (+1) or low (-1) edge along v
        bb = b.BoundBox
        base = App.Vector(0, 0, 0)
        base[u] = lo(ba, u) - lo(bb, u)
        base[v] = (hi(ba, v) + gap + 1 - lo(bb, v)) if side > 0 else \
                  (lo(ba, v) - gap - 1 - hi(bb, v))

        def offset(du, dv, base=base, side=side):
            vector = App.Vector(base)
            vector[u] += du
            vector[v] -= side * dv
            return vector

        def moved(du, dv):
            shape = b.copy()
            shape.translate(offset(du, dv))
            return shape

        def clear(du, dv):
            return a.distToShape(moved(du, dv))[0] >= gap - 1e-6

        def deepest(du):
            step, dv = 4.0, 0.0
            while clear(du, dv + step) and dv + step < 2 * lengths[v] + bb.XLength + bb.YLength:
                dv += step
            while step > 0.05:
                step /= 2
                if clear(du, dv + step):
                    dv += step
            return dv

        def area(du, dv):
            b2 = moved(du, dv).BoundBox
            w = max(hi(ba, u), hi(b2, u)) - min(lo(ba, u), lo(b2, u))
            h = max(hi(ba, v), hi(b2, v)) - min(lo(ba, v), lo(b2, v))
            return w * h

        span = lengths[u]
        side_best = None
        for coarse in range(-int(span * 0.6), int(span * 0.6) + 1, 10):
            dv = deepest(coarse)
            candidate = (area(coarse, dv), coarse, dv)
            side_best = candidate if side_best is None else min(side_best, candidate)
        for fine in [side_best[1] + d / 2 for d in range(-20, 21)]:
            dv = deepest(fine)
            side_best = min(side_best, (area(fine, dv), fine, dv))
        if best is None or side_best[0] < best[0]:
            best = side_best + (moved,)

    _, du, dv, moved = best
    placed = moved(du, dv)
    if a.distToShape(placed)[0] < gap - 1e-6:
        raise ValueError('Interlocked profiles are closer than the part gap')
    pb = placed.BoundBox
    x0, y0 = min(ba.XMin, pb.XMin), min(ba.YMin, pb.YMin)
    return {
        'pair_width_mm': max(ba.XMax, pb.XMax) - x0,
        'pair_height_mm': max(ba.YMax, pb.YMax) - y0,
        'offset_mm': [ba.XMin - x0, ba.YMin - y0],
        'partner_offset_mm': [pb.XMin - x0, pb.YMin - y0],
        'partner_rotation_deg': 180,
    }
