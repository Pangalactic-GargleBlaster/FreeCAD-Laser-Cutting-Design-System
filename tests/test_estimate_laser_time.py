"""Standard-library tests: python3 -m unittest discover -s tests -p test_estimate_laser_time.py."""
import contextlib
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools/manufacturing'))
import estimate_laser_time as laser


class LaserTimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.map = self.folder / 'sheets/map.svg'
        self.map.parent.mkdir()

    def write(self, body, width='100mm', height='100mm', view_box='0 0 100 100'):
        self.map.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
                            f'height="{height}" viewBox="{view_box}">{body}</svg>')
        return self.map

    def test_folder_units_transforms_and_artwork_exclusion(self):
        self.write('<rect width="100" height="100"/><text>Labels are not cuts</text>'
                   '<defs><path d="M 0 0 Q 1 1 2 2"/></defs>'
                   '<g id="sheet-01" transform="translate(50 10) scale(2 -1)">'
                   '<rect width="10" height="20"/>'
                   '<g transform="rotate(90)"><path d="M0 0 L3 0 L3 4 Z"/></g>'
                   '<path stroke="red" d="M0 0 L0 5"/></g>')
        # Triangle lengths after rotate then nonuniform scale: 3 + 8 + sqrt(73).
        report = laser.estimate(self.folder, 2)
        self.assertAlmostEqual(report['totals']['cut_length_mm'], 11 + math.sqrt(73))
        self.assertEqual(report['totals']['cut_contours'], 1)
        self.assertEqual(report['totals']['engrave_length_mm'], 5)
        self.assertIsNone(report['totals']['engrave_seconds'])
        self.assertEqual(report, laser.estimate(self.map, 2))
        self.assertEqual(report, laser.estimate(self.map.parent, 2))

    def test_modal_relative_close_and_no_rapid_moves(self):
        length, contours = laser.path_length('M0 0 3 0 3 4z m100 0 h3v4h-3z')
        self.assertAlmostEqual(length, 12 + 14)
        self.assertEqual(contours, 2)
        self.assertEqual(laser.path_length('M0 0 L3 4 L0 0Z'), (10, 1))
        self.assertEqual(laser.path_length('M0 0 M50 50'), (0, 0))

    def test_multiple_sheets_passes_pierces_and_engraving(self):
        self.write('<g id="sheet-02"><path d="M0 0 H10 V10 H0 Z"/>'
                   '<g style="stroke: #ff0000"><path d="M0 0 L20 0"/></g></g>'
                   '<g id="sheet-01"><path d="M0 0 L30 0 M40 0 L50 0"/>'
                   '<path display="none" d="M0 0 L1000 0"/></g>')
        report = laser.estimate(self.folder, 10, passes=2, pierce_seconds=1,
                                sheet_overhead_seconds=10, engrave_speed=5, engrave_passes=3)
        totals = report['totals']
        self.assertEqual([s['sheet'] for s in report['sheets']], [1, 2])
        self.assertEqual(totals['cut_length_mm'], 80)
        self.assertEqual(totals['cut_seconds'], 16)
        self.assertEqual(totals['cut_contours'], 3)
        self.assertEqual(totals['overhead_seconds'], 26)
        self.assertEqual(totals['engrave_seconds'], 12)
        self.assertEqual(totals['estimated_seconds'], 54)
        self.assertEqual(totals['estimated_seconds'], sum(s['estimated_seconds'] for s in report['sheets']))

    def test_physical_units_and_viewbox(self):
        self.write('<g id="sheet-1"><path d="M0 0 H100"/></g>', width='1in', height='1in')
        self.assertAlmostEqual(laser.estimate(self.map, 1)['totals']['cut_length_mm'], 25.4)
        self.write('<g id="sheet-1"><path d="M0 0 H100"/></g>', width='96px', height='96px')
        self.assertAlmostEqual(laser.estimate(self.map, 1)['totals']['cut_length_mm'], 25.4)
        self.write('<g id="sheet-1"><path d="M0 0 H10"/></g>', width='100mm', height='200mm')
        self.assertEqual(laser.estimate(self.map, 1)['totals']['cut_length_mm'], 10)

    def test_json_cli_speed_units(self):
        self.write('<g id="sheet-01"><path d="M0 0 L60 0"/></g>')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            laser.main([str(self.folder), '--speed', '120', '--speed-unit', 'mm/min', '--json'])
        report = json.loads(output.getvalue())
        self.assertEqual(report['totals']['cut_seconds'], 30)
        self.assertEqual(report['settings']['cut_speed_mm_s'], 2)

    def test_invalid_input_fails_instead_of_undercounting(self):
        for data in ('M0 0 C1 1 2 2 3 3', 'M0 0 A1 1 0 0 0 5 5',
                     'M0 0 L3', 'L0 0', 'M0 0 @ L1 1', 'M0 0 L1e999 1'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                laser.path_length(data)
        self.write('<g id="sheet-01"><path d="M0 0 L10 0"/></g>')
        for kwargs in ({'speed': 0}, {'speed': -1}, {'speed': float('nan')},
                       {'speed': 1, 'passes': 0}, {'speed': 1, 'passes': 1.5},
                       {'speed': 1, 'engrave_speed': -1}, {'speed': 1, 'pierce_seconds': -1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                laser.estimate(self.map, **kwargs)
        self.write('<g id="sheet-01"><path d="M0 0 L10 0"/></g>'
                   '<g id="sheet-01"><path d="M0 0 L10 0"/></g>')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            laser.estimate(self.map, 1)
        self.write('<rect width="100" height="100"/>')
        with self.assertRaisesRegex(ValueError, 'No cut paths'):
            laser.estimate(self.map, 1)
        self.write('<path d="M0 0 L10 0"/>')
        with self.assertRaisesRegex(ValueError, 'Unassigned'):
            laser.estimate(self.map, 1)


if __name__ == '__main__':
    unittest.main()
