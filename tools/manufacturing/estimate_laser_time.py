"""Estimate laser time from a Design System manufacturing folder or map.svg.

Uses the sampled map paths, not machine toolpaths. Runs with standard Python.
"""
import argparse
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
TOKEN = re.compile(NUMBER + r"|[A-Za-z]")
IDENTITY = (1, 0, 0, 1, 0, 0)
NOTES = [
    "Lengths approximate the sampled SVG preview (exporter deflection: 0.2 mm), not the exact DXFs.",
    "Constant-speed estimate; acceleration, corner slowdown, rapid travel, and machine setup are excluded.",
    "Red engraving paths are separate. Optional engraving time traces vectors; it does not estimate filled/raster engraving.",
]


def finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Numbers must be finite")
    return number


def numbers(text):
    tokens = re.findall(NUMBER, text)
    if re.sub(NUMBER, "", text).strip(" ,\t\r\n"):
        raise ValueError(f"Invalid numbers: {text!r}")
    return [finite(t) for t in tokens]


def multiply(a, b):
    """Compose two SVG affine matrices: a(b(point))."""
    aa, ab, ac, ad, ae, af = a
    ba, bb, bc, bd, be, bf = b
    return (aa*ba + ac*bb, ab*ba + ad*bb,
            aa*bc + ac*bd, ab*bc + ad*bd,
            aa*be + ac*bf + ae, ab*be + ad*bf + af)


def transform(text):
    result = IDENTITY
    end = 0
    for match in re.finditer(r"([A-Za-z]+)\s*\(([^)]*)\)", text):
        if text[end:match.start()].strip(" ,\t\r\n"):
            raise ValueError(f"Invalid SVG transform: {text!r}")
        name, raw = match.groups()
        values = numbers(raw)
        if name == "matrix" and len(values) == 6:
            matrix = tuple(values)
        elif name == "translate" and len(values) in (1, 2):
            matrix = (1, 0, 0, 1, values[0], values[1] if len(values) == 2 else 0)
        elif name == "scale" and len(values) in (1, 2):
            matrix = (values[0], 0, 0, values[-1], 0, 0)
        elif name == "rotate" and len(values) in (1, 3):
            angle = math.radians(values[0])
            matrix = (math.cos(angle), math.sin(angle), -math.sin(angle), math.cos(angle), 0, 0)
            if len(values) == 3:
                x, y = values[1:]
                matrix = multiply((1, 0, 0, 1, x, y), multiply(matrix, (1, 0, 0, 1, -x, -y)))
        else:
            raise ValueError(f"Unsupported SVG transform: {match.group(0)}")
        result = multiply(result, matrix)
        end = match.end()
    if text[end:].strip(" ,\t\r\n"):
        raise ValueError(f"Invalid SVG transform: {text!r}")
    return result


def point(matrix, x, y):
    a, b, c, d, e, f = matrix
    return (a*x + c*y + e, b*x + d*y + f)


def path_length(data, matrix=IDENTITY):
    """Measure M/L/H/V/Z paths, counting only nonempty tool-on subpaths."""
    tokens = TOKEN.findall(data)
    if TOKEN.sub("", data).strip(" ,\t\r\n"):
        raise ValueError("Invalid SVG path data")
    x = y = 0.0
    start = None
    active = False
    command = None
    total = 0.0
    contours = 0
    i = 0
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
            if command.upper() not in "MLHVZ":
                raise ValueError(f"Unsupported SVG path command {command!r}; use the unedited Design System map")
            if command.upper() == "Z":
                if start is None:
                    raise ValueError("Close-path before move-to")
                total += math.dist(point(matrix, x, y), point(matrix, *start))
                x, y = start
                command = None
                continue
        if command is None:
            raise ValueError("SVG path requires a command")
        kind = command.upper()
        size = 1 if kind in "HV" else 2
        if i + size > len(tokens) or any(t.isalpha() for t in tokens[i:i+size]):
            raise ValueError(f"Missing coordinates for SVG path command {command}")
        values = [finite(t) for t in tokens[i:i+size]]
        i += size
        relative = command.islower()
        nx, ny = x, y
        if kind in "ML":
            nx, ny = values
            if relative:
                nx += x
                ny += y
        elif kind == "H":
            nx = values[0] + (x if relative else 0)
        elif kind == "V":
            ny = values[0] + (y if relative else 0)
        if kind == "M":
            start = (nx, ny)
            active = False
            command = "l" if relative else "L"
        else:
            if start is None:
                raise ValueError("Line before move-to")
            length = math.dist(point(matrix, x, y), point(matrix, nx, ny))
            if length > 0 and not active:
                contours += 1
                active = True
            total += length
        x, y = nx, ny
    if not math.isfinite(total):
        raise ValueError("Non-finite SVG path length")
    return total, contours


def svg_mm_matrix(root):
    box = numbers(root.get("viewBox", ""))
    if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
        raise ValueError("Map requires a positive SVG viewBox")
    def millimetres(value):
        match = re.fullmatch(r"\s*(" + NUMBER + r")\s*(mm|cm|in|px|pt)?\s*", value)
        if not match:
            raise ValueError(f"Unsupported SVG physical size: {value!r}")
        amount = finite(match[1])
        if amount <= 0:
            raise ValueError("SVG physical size must be positive")
        return amount * {"mm": 1, "cm": 10, "in": 25.4, "px": 25.4/96,
                         "pt": 25.4/72, None: 25.4/96}[match[2]]
    sx = millimetres(root.get("width", "")) / box[2]
    sy = millimetres(root.get("height", "")) / box[3]
    if root.get("preserveAspectRatio", "xMidYMid meet") != "none":
        scale = max(sx, sy) if root.get("preserveAspectRatio", "").endswith("slice") else min(sx, sy)
        sx = sy = scale
    return (sx, 0, 0, sy, -box[0]*sx, -box[1]*sy)


def find_map(path):
    path = Path(path).expanduser()
    if path.is_dir():
        candidates = [path / "sheets/map.svg", path / "map.svg"]
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            raise ValueError("Folder must contain sheets/map.svg or map.svg")
    if not path.is_file():
        raise ValueError(f"Map not found: {path}")
    return path


def read_map(path):
    root = ET.parse(path).getroot()
    base = svg_mm_matrix(root)
    sheets = []
    seen = set()
    def visit(node, matrix, sheet=None, inherited=None):
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in ("defs", "clipPath", "mask", "symbol"):
            return
        style = dict(inherited or {})
        style.update({k: node.get(k) for k in ("stroke", "display", "visibility") if node.get(k) is not None})
        style.update(dict(item.split(":", 1) for item in node.get("style", "").split(";") if ":" in item))
        style = {k.strip(): v.strip() for k, v in style.items()}
        if style.get("display") == "none" or style.get("visibility") in ("hidden", "collapse"):
            return
        matrix = multiply(matrix, transform(node.get("transform", "")))
        match = re.fullmatch(r"sheet-(\d+)", node.get("id", ""))
        if match:
            number = int(match[1])
            if number in seen:
                raise ValueError(f"Duplicate sheet number: {number}")
            seen.add(number)
            sheet = {"sheet": number, "cut_length_mm": 0.0, "cut_contours": 0,
                     "engrave_length_mm": 0.0, "engrave_contours": 0}
            sheets.append(sheet)
        if tag == "path":
            if sheet is None:
                raise ValueError("Unassigned path outside a sheet-N group")
            stroke = style.get("stroke", "").replace(" ", "").lower()
            kind = "engrave" if node.get("id") == "engraving" or stroke in ("red", "#f00", "#ff0000", "rgb(255,0,0)") else "cut"
            length, contours = path_length(node.get("d", ""), matrix)
            sheet[kind + "_length_mm"] += length
            sheet[kind + "_contours"] += contours
        for child in node:
            visit(child, matrix, sheet, style)
    visit(root, base)
    if not sheets or not any(s["cut_length_mm"] > 0 for s in sheets):
        raise ValueError("No cut paths found in sheet-N groups; expected a Design System combined map")
    return sorted(sheets, key=lambda s: s["sheet"])


def estimate(path, speed, *, passes=1, pierce_seconds=0, sheet_overhead_seconds=0,
             engrave_speed=None, engrave_passes=1):
    for name, value in (("speed", speed), ("passes", passes), ("engrave_passes", engrave_passes)):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be positive and finite")
    if int(passes) != passes or int(engrave_passes) != engrave_passes:
        raise ValueError("Pass counts must be integers")
    if engrave_speed is not None and (not math.isfinite(engrave_speed) or engrave_speed <= 0):
        raise ValueError("Engraving speed must be positive and finite")
    for value in (pierce_seconds, sheet_overhead_seconds):
        if not math.isfinite(value) or value < 0:
            raise ValueError("Overheads must be nonnegative and finite")
    source = find_map(path)
    sheets = read_map(source)
    for row in sheets:
        row["cut_seconds"] = row["cut_length_mm"] * passes / speed
        row["engrave_seconds"] = (row["engrave_length_mm"] * engrave_passes / engrave_speed
                                  if engrave_speed is not None else None)
        row["overhead_seconds"] = row["cut_contours"] * passes * pierce_seconds + sheet_overhead_seconds
        row["estimated_seconds"] = row["cut_seconds"] + (row["engrave_seconds"] or 0) + row["overhead_seconds"]
    totals = {key: sum(row[key] for row in sheets) for key in sheets[0] if key != "sheet" and key != "engrave_seconds"}
    totals["engrave_seconds"] = sum(row["engrave_seconds"] for row in sheets) if engrave_speed is not None else None
    return {"source": str(source.resolve()), "sheet_count": len(sheets),
            "settings": {"cut_speed_mm_s": speed, "cut_passes": passes, "pierce_seconds": pierce_seconds,
                         "sheet_overhead_seconds": sheet_overhead_seconds, "engrave_speed_mm_s": engrave_speed,
                         "engrave_passes": engrave_passes},
            "totals": totals, "sheets": sheets, "notes": NOTES}


def duration(seconds):
    seconds = round(seconds)
    return f"{seconds//3600:d}h {(seconds%3600)//60:02d}m {seconds%60:02d}s"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Manufacturing folder, sheets folder, or combined map.svg")
    parser.add_argument("--speed", type=float, required=True, help="Laser cutting speed")
    parser.add_argument("--speed-unit", choices=("mm/s", "mm/min"), default="mm/s", help="Units for both speed options (default: mm/s)")
    parser.add_argument("--passes", type=int, default=1, help="Cut passes (default: 1)")
    parser.add_argument("--pierce-seconds", type=float, default=0, help="Delay per cut contour per pass")
    parser.add_argument("--sheet-overhead-seconds", type=float, default=0, help="Loading/setup allowance per sheet")
    parser.add_argument("--engrave-speed", type=float, help="Optional vector tracing speed; filled engraving is excluded")
    parser.add_argument("--engrave-passes", type=int, default=1)
    parser.add_argument("--per-sheet", action="store_true", help="Also print a per-sheet breakdown")
    parser.add_argument("--json", action="store_true", help="Write the complete report as JSON to stdout")
    args = parser.parse_args(argv)
    divisor = 60 if args.speed_unit == "mm/min" else 1
    try:
        report = estimate(args.input, args.speed / divisor, passes=args.passes,
                          pierce_seconds=args.pierce_seconds, sheet_overhead_seconds=args.sheet_overhead_seconds,
                          engrave_speed=args.engrave_speed / divisor if args.engrave_speed is not None else None,
                          engrave_passes=args.engrave_passes)
    except (ValueError, OSError, ET.ParseError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
        return
    totals = report["totals"]
    print(f"{report['sheet_count']} sheets | {totals['cut_length_mm']/1000:.3f} m of cuts | {totals['cut_contours']} cut contours")
    print(f"Cutting at {args.speed:g} {args.speed_unit}, {args.passes} pass(es): {duration(totals['cut_seconds'])}")
    print(f"Engraving vectors: {totals['engrave_length_mm']/1000:.3f} m" +
          (f" | tracing estimate: {duration(totals['engrave_seconds'])}" if args.engrave_speed is not None else " | time excluded"))
    print(f"Pierce/sheet allowances: {duration(totals['overhead_seconds'])}")
    print(f"Estimated total: {duration(totals['estimated_seconds'])}")
    if args.per_sheet:
        print("Sheet   Cut metres   Contours   Estimated time")
        for row in report["sheets"]:
            print(f"{row['sheet']:5d}   {row['cut_length_mm']/1000:10.3f}   {row['cut_contours']:8d}   {duration(row['estimated_seconds'])}")
    for note in NOTES:
        print("Note: " + note)


if __name__ == "__main__":
    main()
