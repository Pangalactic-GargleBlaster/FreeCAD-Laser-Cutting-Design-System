"""Headless FreeCAD tests for dowel placement in laminated panels."""

import sys
import time
from pathlib import Path

import FreeCAD as App
import Part


PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "freecad" / "DesignSystem"))
# FreeCAD preloads the installed workbench's copy of these modules; test this
# repository's.
for _module in ("finger_joint", "joint_group", "half_lap", "panel", "drawer_components",
                "lamination"):
    if not str(getattr(sys.modules.get(_module), "__file__", PROJECT_DIR)).startswith(
            str(PROJECT_DIR)):
        del sys.modules[_module]

from lamination import add_dowel_holes, dowel_points  # noqa: E402


Z = App.Vector(0, 0, 1)


def ply(z, cut=None):
    shape = Part.makeBox(200, 100, 6, App.Vector(0, 0, z))
    return shape.cut(cut) if cut is not None else shape


def test_points_keep_inside_every_ply():
    # The lower ply has a 40 mm hole at the panel's right end: the dowels
    # must stay keep clear of it as well as of both outlines.
    hole = Part.makeCylinder(20, 20, App.Vector(170, 50, -5))
    plies = [ply(6), ply(0, hole)]
    first, second = dowel_points(plies, Z, 10, step=5)
    for point in (first, second):
        assert 10 - 1e-6 <= point.x <= 190 + 1e-6 and 10 - 1e-6 <= point.y <= 90 + 1e-6
        assert (App.Vector(point.x, point.y, 0) - App.Vector(170, 50, 0)).Length >= 30 - 1e-6
        assert abs(point.z - 12) < 1e-9
    assert (first - second).Length > 150


def test_blank_margin_and_no_room():
    plies = [ply(6), ply(0)]
    first, second = dowel_points(plies, Z, 5, blank=ply(6), blank_keep=40, step=5)
    for point in (first, second):
        assert 40 - 1e-6 <= point.y <= 60 + 1e-6
    try:
        dowel_points(plies, Z, 60)
    except ValueError:
        return
    raise AssertionError("Expected no room for dowels")


def test_holes_go_through_every_ply():
    doc = App.newDocument("Lamination")
    bodies = []
    for index, z in enumerate((6, 0), 1):
        body = doc.addObject("PartDesign::Body", f"Ply{index}")
        base = doc.addObject("Part::Feature", f"Ply{index}Blank")
        base.Shape = ply(z)
        body.BaseFeature = base
        bodies.append(body)
    doc.recompute()
    points = dowel_points([b.Shape for b in bodies], Z, 10)
    add_dowel_holes(bodies, points, Z, 3)
    doc.recompute()
    for body in bodies:
        holes = [f for f in body.Shape.Faces if f.Surface.TypeId == "Part::GeomCylinder"]
        assert len(holes) == 2, len(holes)
        assert abs(body.Shape.Volume - (200 * 100 * 6 - 2 * 3.14159265 * 9 * 6)) < 1
    App.closeDocument(doc.Name)


for test in (test_points_keep_inside_every_ply, test_blank_margin_and_no_room,
             test_holes_go_through_every_ply):
    start = time.time()
    test()
    print(f"PASS {test.__name__} [{time.time() - start:.2f} s]")
print("LAMINATION TESTS PASSED")
