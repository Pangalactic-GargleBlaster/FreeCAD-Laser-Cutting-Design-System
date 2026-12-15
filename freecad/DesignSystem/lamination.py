"""Dowel alignment for laminated panels.

A laminated panel is a stack of plies glued face to face. Two dowels through
every ply align the stack while the glue sets. The dowels go as far apart as
the plies allow, each keeping an edge margin inside every ply's outline and,
optionally, a wider margin inside the unjointed blank, clear of finger roots.

The search is in 2D: each ply's broad-face outline is projected onto the
outer face's plane and discretized, and a grid of points is tested against
every outline at once (numpy).
"""

import FreeCAD as App
import numpy


LINEAR_TOLERANCE = 1e-7


def broad_face(shape, outward):
    """The largest planar face of a ply whose normal points along outward."""
    faces = [face for face in shape.Faces
             if face.Surface.TypeId == "Part::GeomPlane"
             and face.normalAt(0, 0).dot(outward) > 1 - LINEAR_TOLERANCE]
    if not faces:
        raise ValueError("The ply has no planar face along the outward direction.")
    return max(faces, key=lambda face: face.Area)


def _outline_segments(face, origin, u, v, deflection):
    """The face's boundary as 2D segments (N, 2, 2) in the (u, v) frame at origin."""
    segments = []
    for edge in face.Edges:
        points = [(p - origin) for p in edge.discretize(Deflection=deflection)]
        uv = [(p.dot(u), p.dot(v)) for p in points]
        segments += [(uv[i], uv[i + 1]) for i in range(len(uv) - 1)]
    return numpy.array(segments, dtype=float)


def _clear_points(points, segments, keep):
    """Which (u, v) points are inside the outline and at least keep from it."""
    a, b = segments[:, 0], segments[:, 1]
    x, y = points[:, 0:1], points[:, 1:2]
    # Even-odd rule: count crossings of a ray along +u.
    straddles = (a[:, 1] > y) != (b[:, 1] > y)
    with numpy.errstate(divide="ignore", invalid="ignore"):
        cross_u = a[:, 0] + (y - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1])
    inside = numpy.count_nonzero(straddles & (cross_u > x), axis=1) % 2 == 1
    d = b - a
    length2 = numpy.maximum((d ** 2).sum(axis=1), 1e-18)
    t = numpy.clip(((x - a[:, 0]) * d[:, 0] + (y - a[:, 1]) * d[:, 1]) / length2, 0, 1)
    gap2 = (x - a[:, 0] - t * d[:, 0]) ** 2 + (y - a[:, 1] - t * d[:, 1]) ** 2
    return inside & (gap2.min(axis=1) >= keep ** 2)


def dowel_points(plies, outward, keep, blank=None, blank_keep=None, step=15.0,
                 deflection=0.01):
    """Two dowel centres on the outer ply's broad face, as far apart as fits.

    plies: ply shapes, outer ply first. outward: the stack's outward normal.
    A centre keeps keep inside every ply's broad-face outline and, if blank is
    given, blank_keep inside the blank's. The test is 2D, on the outlines
    projected along outward and discretized to within deflection.

    Points on a step grid that pass are candidates; the first is the one
    farthest from their centroid, the second the one farthest from the first.
    Raises ValueError when fewer than two fit.
    """
    outward = App.Vector(outward).normalize()
    u = (App.Vector(1, 0, 0) if abs(outward.x) < 0.9 else App.Vector(0, 1, 0))
    u = (u - outward * u.dot(outward)).normalize()
    v = outward.cross(u)
    outer = broad_face(plies[0], outward)
    origin = outer.Vertexes[0].Point
    tests = [(broad_face(ply, outward), keep) for ply in plies]
    if blank is not None:
        tests.append((broad_face(blank, outward), keep if blank_keep is None else blank_keep))
    outlines = [(_outline_segments(face, origin, u, v, deflection), margin)
                for face, margin in tests]
    first_outline = outlines[0][0].reshape(-1, 2)
    lo, hi = first_outline.min(axis=0), first_outline.max(axis=0)
    grid_u, grid_v = numpy.meshgrid(numpy.arange(lo[0], hi[0] + 1e-9, step),
                                    numpy.arange(lo[1], hi[1] + 1e-9, step))
    points = numpy.column_stack([grid_u.ravel(), grid_v.ravel()])
    ok = numpy.ones(len(points), dtype=bool)
    for segments, margin in outlines:
        ok[ok] = _clear_points(points[ok], segments, margin)
    candidates = points[ok]
    if len(candidates) < 2:
        raise ValueError("No room for dowel holes.")
    center = candidates.mean(axis=0)
    first = candidates[numpy.argmax(((candidates - center) ** 2).sum(axis=1))]
    second = candidates[numpy.argmax(((candidates - first) ** 2).sum(axis=1))]
    return tuple(origin + u * float(c[0]) + v * float(c[1]) for c in (first, second))


def add_dowel_holes(bodies, points, outward, radius, radius_expression=None,
                    label="Dowel hole"):
    """Cut a hole of radius at each point through every ply body of a stack.

    bodies: PartDesign bodies, outer ply first; points lie on the outer face.
    Returns the hole features.
    """
    outward = App.Vector(outward).normalize()
    depth = sum(broad_planes_thickness(body.Shape, outward) for body in bodies)
    holes = []
    for index, point in enumerate(points, 1):
        for body in bodies:
            hole = body.newObject("PartDesign::SubtractiveCylinder",
                                  f"{body.Name}Dowel{index}")
            hole.Label = f"{label} {index}"
            hole.Radius = radius
            if radius_expression:
                hole.setExpression("Radius", radius_expression)
            hole.Height = depth + 2
            hole.Placement = App.Placement(point + outward * 1.0,
                                           App.Rotation(App.Vector(0, 0, 1), -outward))
            holes.append(hole)
    return holes


def broad_planes_thickness(shape, outward):
    """A ply's thickness along outward."""
    face = broad_face(shape, outward)
    back = broad_face(shape, -outward)
    return abs((face.Vertexes[0].Point - back.Vertexes[0].Point).dot(outward))
