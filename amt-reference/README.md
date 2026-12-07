# AMT (Mach3) Reference Programs

Sample `.tap` files from the original AMT S-6044 concrete printer workstation (SheetCAM `Mach3.scpost`, 30 mm nozzle) kept as a baseline reference for the Klipper + OrcaSlicer conversion documented in [../CONVERSION.md](../CONVERSION.md).

## Included examples

- [`kv_30mm.tap`](kv_30mm.tap) & [`kv_30mm.stl`](kv_30mm.stl) — 300×300 mm centerline square cup (330×330×180 mm outer solid, 30 mm wall, 12 mm base; straight `G01` walls + 90° corners, continuous `S20000 M03`).
- [`c_1_30mm.tap`](c_1_30mm.tap) & [`c_1_30mm.stl`](c_1_30mm.stl) — Ø300 mm centerline cylinder (Ø330×180 mm outer solid, 30 mm wall, 12 mm base; native `G02`/`G03` incremental `I`/`J` arcs, continuous `S20000 M03`).
- [`cement_volume.py`](cement_volume.py) — standalone stdlib script to calculate and compare cement volume (`L`), `L/m`, flow rate (`L/min`), equivalent auger RPM, and mix mass across `.tap` and Klipper `.gcode` files:
  ```bash
  python3 amt-reference/cement_volume.py amt-reference/kv_30mm.tap amt-reference/c_1_30mm.tap path/to/part.gcode
  ```

## Summary of the original AMT workstation (82 `.tap` files + `PLC4x-G2.xml`)

- **No synchronized extruder axis:** 0 of 82 `.tap` files contain an `E` or `A` axis. The auger/mixer is driven as a fixed-speed spindle (`S20000 M03` on, `M05` off; 73/82 files use constant `S20000`).
- **Mach3 motor limits (`PLC4x-G2.xml`):**
  - X / Y: `Vel0 = Vel1 = 100 mm/s`, `Acc0 = Acc1 = 300 mm/s²`, `Steps0 = Steps1 = 428.5`
  - Z: `Vel2 = 22.37 mm/s`, `Acc2 = 200 mm/s²`, `Steps2 = 232` (negative Z moves upward in the `.tap` programs: `Z-12`, `Z-24`, ...)
  - Motion mode: `PathMode = 2` (Constant Velocity / CV mode), `LookAhead = 20`, `IJMode = 1` (incremental `I`/`J`)
- **Typical print feedrates:** `F7000`–`F7500` mm/min (`117–125 mm/s`, capped by Mach3 to `100 mm/s`); Z plunge/step `F1400`–`F3000` mm/min (capped to `22.37 mm/s`).
- **Layer transitions:** Continuous shapes (`kv_30mm.tap`, `c_1_30mm.tap`) keep `M03` running through Z-steps; multi-island / fence programs (`Забор.tap`, ~15/82 files) toggle `M05` / `M03` per layer.
