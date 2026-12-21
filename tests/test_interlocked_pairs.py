"""Unit tests for expanding interlocked-pair placements (no FreeCAD needed)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "manufacturing"))
import interlocked_pairs  # noqa: E402

RECORDS = {
    "A": {"body_name": "A", "width_mm": 500.0, "height_mm": 120.0,
          "interlock": {"role": "first", "partner": "B",
                        "pair_width_mm": 500.0, "pair_height_mm": 160.0,
                        "offset_mm": [0.0, 40.0], "partner_offset_mm": [0.0, 0.0],
                        "partner_rotation_deg": 180}},
    "B": {"body_name": "B", "width_mm": 500.0, "height_mm": 120.0,
          "interlock": {"role": "second", "partner": "A"}},
    "C": {"body_name": "C", "width_mm": 50.0, "height_mm": 20.0},
}


def placement(rotation, w, h):
    return {"body_name": "A", "x_mm": 10.0, "y_mm": 20.0,
            "width_mm": w, "height_mm": h, "rotation_deg": rotation}


class InterlockedPairsTest(unittest.TestCase):
    def test_lookup(self):
        self.assertEqual(interlocked_pairs.seconds(RECORDS), {"B": "A"})
        self.assertEqual(interlocked_pairs.packing_dims(RECORDS, "A"), (500.0, 160.0))
        self.assertEqual(interlocked_pairs.packing_dims(RECORDS, "C"), (50.0, 20.0))

    def test_unrotated(self):
        a, b = interlocked_pairs.expand(placement(0, 500.0, 160.0), RECORDS)
        self.assertEqual((a["x_mm"], a["y_mm"], a["rotation_deg"]), (10.0, 60.0, 0))
        self.assertEqual((b["x_mm"], b["y_mm"], b["rotation_deg"]), (10.0, 20.0, 180))

    def test_rotated_stays_inside_pair_rectangle(self):
        group = placement(90, 160.0, 500.0)
        parts = interlocked_pairs.expand(group, RECORDS)
        self.assertEqual([p["rotation_deg"] for p in parts], [90, 270])
        for p in parts:
            self.assertGreaterEqual(p["x_mm"], group["x_mm"])
            self.assertGreaterEqual(p["y_mm"], group["y_mm"])
            self.assertLessEqual(p["x_mm"] + p["width_mm"], group["x_mm"] + 160.0)
            self.assertLessEqual(p["y_mm"] + p["height_mm"], group["y_mm"] + 500.0)
        # A sat 40 mm up in the pair, so after a quarter turn it sits left of B.
        self.assertEqual(parts[0]["x_mm"], 10.0)
        self.assertEqual(parts[1]["x_mm"], 50.0)

    def test_collapse_round_trip(self):
        group = placement(90, 160.0, 500.0)
        first = interlocked_pairs.expand(group, RECORDS)[0]
        self.assertEqual(interlocked_pairs.collapse(first), group)

    def test_plain_bodies_pass_through(self):
        plain = {"body_name": "C", "x_mm": 0, "y_mm": 0, "width_mm": 50.0,
                 "height_mm": 20.0, "rotation_deg": 0}
        self.assertEqual(interlocked_pairs.expand(plain, RECORDS), [plain])


if __name__ == "__main__":
    unittest.main()
