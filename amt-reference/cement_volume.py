#!/usr/bin/env python3
from __future__ import annotations

import argparse
import math
import re
import statistics
from dataclasses import dataclass
from pathlib import Path

ROTATION_DISTANCE_MM = 324.0  # klipper/printer.cfg [extruder] rotation_distance
_TOKEN_RE = re.compile(r"([A-Za-z])([+-]?(?:\d+\.?\d*|\.\d+))")


@dataclass
class VolumeReport:
    name: str
    kind: str
    width_mm: float
    layer_h_mm: float
    print_dist_m: float
    speed_mm_s: float
    mm3_per_mm: float
    flow_l_min: float
    flow_mm3_s: float
    auger_rpm: float
    volume_l: float
    spindle_volume_l: float | None
    mass_kg: float
    print_min: float
    features: list[tuple[str, float, float, float, float]] | None = None  # (feat, dist_m, mm3_per_mm, flow_l_min, rpm)


def stadium_area_mm2(width_mm: float, height_mm: float) -> float:
    if width_mm <= height_mm:
        return math.pi * (width_mm / 2.0) ** 2
    return (width_mm - height_mm) * height_mm + math.pi * (height_mm / 2.0) ** 2


def _infer_width_mm(path: Path, text: str, default_mm: float) -> float:
    for src in (path.name, text[:600]):
        m = re.search(r"(\d+(?:\.\d+)?)\s*mm", src, re.IGNORECASE)
        if m:
            val = float(m.group(1))
            if 15.0 <= val <= 80.0:
                return val
    return default_mm


def analyze_tap(
    path: Path,
    *,
    width_override: float | None,
    height_override: float | None,
    density_kg_l: float,
    max_xy_mm_s: float = 100.0,
    max_z_mm_s: float = 22.37,
    filament_d_mm: float = 30.0,
) -> VolumeReport:
    text = path.read_text(encoding="latin-1", errors="replace")
    width_mm = width_override or _infer_width_mm(path, text, 30.0)

    x = y = z = 0.0
    f = 0.0
    mode = "G00"
    spindle = False
    print_dist_mm = 0.0
    spindle_time_s = 0.0
    print_speeds: list[tuple[float, float]] = []
    z_levels: list[float] = []

    for raw in text.splitlines():
        line = re.sub(r"\(.*?\)", "", raw).strip()
        line = re.sub(r"^N\d+\s*", "", line)
        if not line:
            continue
        vals: dict[str, float] = {}
        for k, v in re.findall(r"([A-Z])([-+]?\d*\.?\d+)", line.upper()):
            if k == "G":
                g = int(float(v))
                if g in (0, 1, 2, 3):
                    mode = f"G0{g}"
            elif k == "M":
                m = int(float(v))
                if m == 3:
                    spindle = True
                elif m in (5, 30):
                    spindle = False
            else:
                vals[k] = float(v)
        if "F" in vals:
            f = vals["F"]
        if not any(k in vals for k in "XYZ"):
            continue

        nx, ny, nz = vals.get("X", x), vals.get("Y", y), vals.get("Z", z)
        rapid = mode == "G00"
        req_v = max_xy_mm_s if rapid else (f / 60.0 if f > 0 else max_xy_mm_s)

        if mode in ("G02", "G03") and ("I" in vals or "J" in vals):
            cx, cy = x + vals.get("I", 0.0), y + vals.get("J", 0.0)
            r = math.hypot(x - cx, y - cy)
            a0 = math.atan2(y - cy, x - cx)
            a1 = math.atan2(ny - cy, nx - cx)
            sweep = a1 - a0
            if mode == "G02":
                while sweep >= -1e-9:
                    sweep -= 2.0 * math.pi
            else:
                while sweep <= 1e-9:
                    sweep += 2.0 * math.pi
            dxy = abs(sweep) * r
            dist = math.hypot(dxy, abs(nz - z))
            spd = min(req_v, max_xy_mm_s)
            dt = dist / spd if spd > 0 else 0.0
            if spindle and not rapid and dxy > 1e-6:
                print_dist_mm += dxy
                spindle_time_s += dt
                print_speeds.append((dxy, spd))
                z_levels.append(round(nz, 2))
            x, y, z = nx, ny, nz
            continue

        dxy = math.hypot(nx - x, ny - y)
        dz = abs(nz - z)
        if dxy < 1e-6 and dz > 1e-6:
            spd = min(req_v, max_z_mm_s)
            if spindle and spd > 0:
                spindle_time_s += dz / spd
        elif dxy > 1e-6:
            spd = min(req_v, max_xy_mm_s)
            if dz > 1e-6:
                spd = min(spd, max_z_mm_s * math.hypot(dxy, dz) / dz)
            dt = math.hypot(dxy, dz) / spd if spd > 0 else 0.0
            if spindle and not rapid:
                print_dist_mm += dxy
                spindle_time_s += dt
                print_speeds.append((dxy, spd))
                z_levels.append(round(nz, 2))
        x, y, z = nx, ny, nz

    uniq_z = sorted(set(z_levels))
    z_diffs = [round(abs(b - a), 2) for a, b in zip(uniq_z, uniq_z[1:]) if 4.0 <= abs(b - a) <= 30.0]
    layer_h = height_override or (statistics.median(z_diffs) if z_diffs else 12.0)

    area = stadium_area_mm2(width_mm, layer_h)
    w_speed = sum(d * v for d, v in print_speeds) / print_dist_mm if print_dist_mm > 0 else 0.0
    flow_mm3_s = area * w_speed
    flow_l_min = flow_mm3_s * 60.0 / 1e6
    a_fil = math.pi * (filament_d_mm / 2.0) ** 2
    auger_rpm = (flow_mm3_s / a_fil) / ROTATION_DISTANCE_MM * 60.0 if a_fil > 0 else 0.0

    geom_vol_l = print_dist_mm * area / 1e6
    spindle_vol_l = spindle_time_s * flow_mm3_s / 1e6

    return VolumeReport(
        name=path.name,
        kind="AMT .tap",
        width_mm=width_mm,
        layer_h_mm=layer_h,
        print_dist_m=print_dist_mm / 1000.0,
        speed_mm_s=w_speed,
        mm3_per_mm=area,
        flow_l_min=flow_l_min,
        flow_mm3_s=flow_mm3_s,
        auger_rpm=auger_rpm,
        volume_l=geom_vol_l,
        spindle_volume_l=spindle_vol_l,
        mass_kg=spindle_vol_l * density_kg_l,
        print_min=spindle_time_s / 60.0,
    )


def analyze_gcode(
    path: Path,
    *,
    density_kg_l: float,
    max_xy_mm_s: float = 60.0,
    filament_d_mm: float = 30.0,
) -> VolumeReport:
    x = y = e = f = 0.0
    abs_xyz = abs_e = True
    fil_d = filament_d_mm
    cur_width = cur_height = 0.0
    cur_feat = ""
    print_dist_mm = total_e_mm = print_time_s = 0.0
    widths: list[float] = []
    heights: list[float] = []
    feat_acc: dict[str, list[float]] = {}  # feat -> [dist_mm, e_mm, time_s]

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw.strip()
        if s.startswith("; filament_diameter:"):
            try:
                fil_d = float(s.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif s.startswith(";TYPE:"):
            cur_feat = s[6:].strip()
        elif s.startswith(";WIDTH:"):
            try:
                cur_width = float(s[7:].strip())
            except ValueError:
                pass
        elif s.startswith(";HEIGHT:"):
            try:
                cur_height = float(s[8:].strip())
            except ValueError:
                pass

        code = s.split(";", 1)[0].strip()
        if not code:
            continue
        parts = code.split()
        cmd = parts[0].upper()
        if cmd == "G90":
            abs_xyz = True
            continue
        if cmd == "G91":
            abs_xyz = False
            continue
        if cmd == "M82":
            abs_e = True
            continue
        if cmd == "M83":
            abs_e = False
            continue

        params = {m.group(1).upper(): float(m.group(2)) for tok in parts[1:] if (m := _TOKEN_RE.fullmatch(tok))}
        if cmd == "G92":
            if "X" in params:
                x = params["X"]
            if "Y" in params:
                y = params["Y"]
            if "E" in params:
                e = params["E"]
            continue
        if cmd not in ("G0", "G1"):
            continue

        if "F" in params:
            f = params["F"]
        nx = (params["X"] if abs_xyz else x + params["X"]) if "X" in params else x
        ny = (params["Y"] if abs_xyz else y + params["Y"]) if "Y" in params else y
        ne = (params["E"] if abs_e else e + params["E"]) if "E" in params else e
        dxy = math.hypot(nx - x, ny - y)
        de = ne - e
        if "E" in params and de > 1e-6 and dxy > 1e-6:
            spd = min(f / 60.0, max_xy_mm_s) if f > 0 else max_xy_mm_s
            dt = dxy / spd if spd > 0 else 0.0
            print_dist_mm += dxy
            total_e_mm += de
            print_time_s += dt
            acc = feat_acc.setdefault(cur_feat or "Unknown", [0.0, 0.0, 0.0])
            acc[0] += dxy
            acc[1] += de
            acc[2] += dt
            if cur_width > 0:
                widths.append(cur_width)
            if cur_height > 0:
                heights.append(cur_height)
        x, y, e = nx, ny, ne

    a_fil = math.pi * (fil_d / 2.0) ** 2
    vol_mm3 = total_e_mm * a_fil
    vol_l = vol_mm3 / 1e6
    w_speed = print_dist_mm / print_time_s if print_time_s > 0 else 0.0
    flow_mm3_s = vol_mm3 / print_time_s if print_time_s > 0 else 0.0
    flow_l_min = flow_mm3_s * 60.0 / 1e6
    auger_rpm = (total_e_mm / print_time_s) / ROTATION_DISTANCE_MM * 60.0 if print_time_s > 0 else 0.0
    mm3_per_mm = vol_mm3 / print_dist_mm if print_dist_mm > 0 else 0.0

    feat_rows = []
    for fname, (fd, fe, ft) in sorted(feat_acc.items()):
        fv = fe * a_fil
        f_mm3_mm = fv / fd if fd > 0 else 0.0
        f_l_min = (fv / ft) * 60.0 / 1e6 if ft > 0 else 0.0
        f_rpm = (fe / ft) / ROTATION_DISTANCE_MM * 60.0 if ft > 0 else 0.0
        feat_rows.append((fname, fd / 1000.0, f_mm3_mm, f_l_min, f_rpm))

    return VolumeReport(
        name=path.name,
        kind="Klipper",
        width_mm=statistics.median(widths) if widths else 30.0,
        layer_h_mm=statistics.median(heights) if heights else 13.0,
        print_dist_m=print_dist_mm / 1000.0,
        speed_mm_s=w_speed,
        mm3_per_mm=mm3_per_mm,
        flow_l_min=flow_l_min,
        flow_mm3_s=flow_mm3_s,
        auger_rpm=auger_rpm,
        volume_l=vol_l,
        spindle_volume_l=None,
        mass_kg=vol_l * density_kg_l,
        print_min=print_time_s / 60.0,
        features=feat_rows if len(feat_rows) > 1 else None,
    )


def print_table(reports: list[VolumeReport], density_kg_l: float) -> None:
    hdr = (
        f"{'File':<34} {'Type':<8} {'Bead(mm)':>9} {'Dist(m)':>8} {'Spd':>6} "
        f"{'mm3/mm':>7} {'L/min':>6} {'RPM':>5} {'Vol(L)':>7} {'Spin(L)':>7} {'Mass(kg)':>8}"
    )
    print(hdr)
    print("-" * len(hdr))
    for r in reports:
        bead = f"{r.width_mm:.0f}x{r.layer_h_mm:.0f}"
        spin = f"{r.spindle_volume_l:7.2f}" if r.spindle_volume_l is not None else "      -"
        name = r.name if len(r.name) <= 34 else r.name[:31] + "..."
        print(
            f"{name:<34} {r.kind:<8} {bead:>9} {r.print_dist_m:>8.1f} {r.speed_mm_s:>6.1f} "
            f"{r.mm3_per_mm:>7.1f} {r.flow_l_min:>6.2f} {r.auger_rpm:>5.2f} "
            f"{r.volume_l:>7.2f} {spin} {r.mass_kg:>8.1f}"
        )
        if r.features:
            for fname, fd, f_mm3, f_lmin, f_rpm in r.features:
                label = f"  └─ {fname}"
                print(
                    f"{label:<34} {'':<8} {'':>9} {fd:>8.1f} {'':>6} "
                    f"{f_mm3:>7.1f} {f_lmin:>6.2f} {f_rpm:>5.2f}"
                )
    print(f"\nNote: mm3/mm = cement volume per mm of bead (= bead cross-section area in mm2; divide by 1000 for L/m).")
    print(f"      Mass uses density={density_kg_l:.2f} kg/L; RPM assumes rotation_distance={ROTATION_DISTANCE_MM:.0f} mm.")
    print("      For .tap files, Vol(L) = path length x stadium bead area; Spin(L) includes spindle-ON Z-steps at steady rate.")


def main() -> None:
    p = argparse.ArgumentParser(description="Calculate and compare cement volume/flow for AMT .tap and Klipper .gcode files.")
    p.add_argument("files", nargs="+", type=Path, help=".tap and/or .gcode files")
    p.add_argument("--width", type=float, help="Override bead width in mm for .tap files (default: inferred from name or 30)")
    p.add_argument("--layer-height", type=float, help="Override layer height in mm for .tap files (default: inferred from Z steps)")
    p.add_argument("--density", type=float, default=1.52, help="Mix density in kg/L (default: 1.52 from Cement filament.json)")
    p.add_argument("--tap-max-speed", type=float, default=100.0, help="Mach3 max XY speed mm/s (default: 100 from PLC4x-G2.xml)")
    p.add_argument("--klipper-max-speed", type=float, default=60.0, help="Klipper max XY speed mm/s (default: 60 from printer.cfg)")
    args = p.parse_args()

    reports: list[VolumeReport] = []
    for f in args.files:
        if f.suffix.lower() == ".tap":
            reports.append(
                analyze_tap(
                    f,
                    width_override=args.width,
                    height_override=args.layer_height,
                    density_kg_l=args.density,
                    max_xy_mm_s=args.tap_max_speed,
                )
            )
        else:
            reports.append(
                analyze_gcode(
                    f,
                    density_kg_l=args.density,
                    max_xy_mm_s=args.klipper_max_speed,
                )
            )
    print_table(reports, args.density)


if __name__ == "__main__":
    main()
