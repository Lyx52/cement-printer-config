# AMT (Mach3) → Klipper + OrcaSlicer Conversion Reference

Traceability log of where every setting in `klipper/printer.cfg`, `klipper/mainsail.cfg`, the OrcaSlicer JSON profiles, and `orcaslicer/config.json` comes from, compared against the original AMT Mach3 controller (`PLC4x-G2.xml` and the sample `.tap` files in [amt-reference/](amt-reference/README.md)).

---

## 1. Core Architectural Shift

| Behavior | Original AMT (Mach3 + `.tap`) | New System (Klipper + OrcaSlicer) |
|---|---|---|
| **Auger drive** | Fixed-speed spindle (`M03 S20000` / `M05`), decoupled from gantry speed. | Synchronized `E` stepper (`rotation_distance: 324`), locked to `gantry_speed × (E/mm)`. |
| **Cornering** | Mach3 CV mode (`PathMode: 2`) + native `G02`/`G03` arcs keep speed steady. | Klipper junction deviation (`square_corner_velocity`) on linear segments (`G1`). |
| **Flow control** | Manual open-loop override (no camera feedback or bed mesh). | Live `M221` mid-bead (via 30 mm split moves), camera width loop (`cement-printer`), bed mesh, safe-area `primetune`. |

**Design goal:** Keep Klipper's synchronized `E` and closed-loop `M221`, while eliminating FDM defaults that cause abrupt auger RPM swings (corner braking, pressure-advance spikes, inner/outer wall flow steps, and post-processing feedrate bugs).

---

## 2. Klipper Settings (`klipper/printer.cfg`)

| Setting | Value | Previous / AMT Baseline | Derivation / Why |
|---|---|---|---|
| `max_velocity` | `60` mm/s | AMT `PLC4x-G2.xml`: `Vel0/1 = 100` mm/s | Conservative gantry cruise speed for 30 mm concrete nozzle; matches OrcaSlicer `60 mm/s` wall speed. |
| `max_accel` | `300` mm/s² | AMT `PLC4x-G2.xml`: `Acc0/1 = 300` mm/s² | Matches original AMT gantry X/Y acceleration directly. |
| `max_z_velocity` | `20` mm/s | AMT `PLC4x-G2.xml`: `Vel2 = 22.37` mm/s | Rounded down slightly from AMT's `22.37 mm/s` Z limit. |
| `max_z_accel` | `60` mm/s² | AMT `PLC4x-G2.xml`: `Acc2 = 200` mm/s² | Conservative Z acceleration for heavy printhead/hopper. |
| `square_corner_velocity` | `15.0` mm/s | Was `3.0` (plastic FDM default); AMT used CV mode (`PathMode: 2`) | At `3.0`, Klipper braked from `60 → 45 mm/s` on every 5–7° curved chord in `3D Sols`, causing rapid auger chatter (`CV 21.7%`). At `15.0` (`jd = 0.311 mm` at `300 mm/s²`), smooth 7° chords stay at full `60 mm/s` while 90° corners stay gentler than `20.0`. Test `20.0` only after dry air-testing gantry stiffness. |
| `[extruder] rotation_distance` | `324` mm | Hardware measurement | Auger displacement per revolution for `filament_diameter: 30.0`, `nozzle_diameter: 30.0`. At `60 mm/s` and `E/mm = 0.50`, auger runs at `30 / 324 × 60 = 5.56 rpm`. |
| `[extruder] pressure_advance` | `0.0` | Was `0.1` (`smooth_time: 0.05`) | Measured concrete process lag (`tools/autocal`) is `~3.4 s`. A `0.1 s` PA term cannot compensate nozzle pressure and only adds sharp E-motor overshoot spikes (>120% median) after corners/chords. |
| `[extruder] max_extrude_only_velocity` / `accel` | `60` / `100` | Hardware limit | Safe auger limits for stationary primes/retracts; synced into `Cement printer.json`. |
| `[extruder] min_temp` / `min_extrude_temp` | `-273.15` | Cold concrete (no heater) | Bypasses Klipper's thermal extrusion interlock. |

---

## 3. Pause / Resume Safety (`klipper/mainsail.cfg`)

| Behavior | Implementation | Derivation / Why |
|---|---|---|
| **Save exact pause XYZ** | `[gcode_macro PAUSE]` stores `paused_x`, `paused_y`, `paused_z`, `has_paused_pos = True` from `printer.gcode_move.gcode_position` before `PAUSE_BASE` (cleared on `CANCEL_PRINT` and after `RESUME`). | Klipper's `PAUSE_BASE` saves state internally, which Jinja macros cannot read back directly (`gcode_move` does not expose `saved_states`). |
| **Z-first collision-free return** | `[gcode_macro RESUME]` computes `safe_z = min(max_z, max(cur_z, paused_z + 30))`, lifts vertically (`G1 Z{safe_z}`), moves horizontally (`G1 X{paused_x} Y{paused_y}`), lowers vertically (`G1 Z{paused_z}`), then calls `RESUME_BASE`. | Stock `RESUME_BASE` moves in one 3D diagonal from current XYZ to paused XYZ. On tall prints (e.g. `3D Sols` layer 54 at `Z = 693 mm`), resuming from a low safe-area or jogged Z (`13–213 mm`) cuts `-58` to `-96 mm` into the model. Z-first guarantees `+30+ mm` clearance at every layer. |
| **Preserve tuned `M221` flow** | Captures `tuned_flow = (printer.gcode_move.extrude_factor * 100)|round(1)` before `RESUME_BASE` and re-applies `M221 S{tuned_flow}` after. | `RESUME_BASE` (`RESTORE_GCODE_STATE`) restores the pre-pause extrude factor, which would temporarily undo a flow dialed in during `PAUSE` / `primetune`. |

---

## 4. OrcaSlicer Profiles

### `Cement filament.json`
| Setting | Value | Previous | Derivation / Why |
|---|---|---|---|
| `filament_diameter` | `30` mm | `30` mm | Matches `printer.cfg` (`A_fil = π × 15² = 706.86 mm²`). |
| `filament_max_volumetric_speed` | `21200` mm³/s | `30000` mm³/s | Derived from steady outer-wall flow: for `30 mm` bead width × `13 mm` layer height, stadium area `A = (30 - 13)×13 + π×6.5² = 353.73 mm²`; at `60 mm/s`, `Q = 353.73 × 60 = 21,224 mm³/s`. Capping at `21200` forces OrcaSlicer to slow XY proportionally when Arachne widens inner walls (e.g. `42.8 mm`), eliminating the `5.56 → 7.90 rpm` (+42%) auger jump between outer and inner walls. |
| `filament_retraction_length` | `0` | `0` | Concrete auger does not retract like plastic filament. |
| `slow_down_for_layer_cooling` | `0` | `0` | Prevents slicer from arbitrarily slowing short layers (no plastic cooling fan). |

### `Cement Global Settings.json`
| Setting | Value | Previous | Derivation / Why |
|---|---|---|---|
| `initial_layer_print_height` / `initial_layer_speed` | `17` mm / `45` mm/s | Intentional | Thicker, slower first layer for bed leveling tolerance & adhesion (`A = 448 mm²`, `Q = 20,159 mm³/s` = `5.28 rpm`, naturally matching upper-layer auger speed without hitting the `21200 mm³/s` cap). |
| `layer_height` | `13` mm | Intentional | Upper-layer height from layer 2 onward (`A = 353.7 mm²`, `Q = 21,224 mm³/s` = `5.56 rpm` at `60 mm/s` — only ~5% above layer 1). |
| `outer_wall_speed` / `inner_wall_speed` / infill speeds | `60` mm/s | `60` mm/s | Unified target print speed matching `printer.cfg` `max_velocity`. |
| `inner_wall_acceleration` | `300` mm/s² | `100` mm/s² | Matched to `outer_wall_acceleration: 300` and `default_acceleration: 300` (and AMT's `300 mm/s²`). At `100 mm/s²`, inner-wall curves/corners dragged auger speed down much longer than outer walls. |
| `max_volumetric_extrusion_rate_slope` | `0` | `5` | Disabled plastic-specific flow-slope limiting (`5 mm³/s²` is for 0.4 mm plastic nozzles, orders of magnitude too small for `21200 mm³/s` concrete). |
| `enable_arc_fitting` | `0` | `0` | Keeps linear `G1` moves so `01_split_moves.py` can split long walls to `<= 30 mm` for responsive mid-bead `M221` updates (`square_corner_velocity: 15.0` handles smooth cornering on chords). |

### `Cement printer.json`
| Setting | Value | Previous | Derivation / Why |
|---|---|---|---|
| `machine_max_speed_x` / `y` | `60` mm/s | `75` mm/s | Synced with `printer.cfg` `max_velocity: 60`. |
| `machine_max_speed_z` | `20` mm/s | `45` mm/s | Synced with `printer.cfg` `max_z_velocity: 20`. |
| `machine_max_acceleration_x` / `y` | `300` mm/s² | `300` mm/s² | Synced with `printer.cfg` `max_accel: 300` (and AMT `Acc0/1 = 300`). |
| `machine_max_acceleration_z` | `60` mm/s² | `200` mm/s² | Synced with `printer.cfg` `max_z_accel: 60`. |
| `machine_max_acceleration_e` | `100` mm/s² | `1200` mm/s² | Synced with `printer.cfg` `max_extrude_only_accel: 100`. |
| `before_layer_change_gcode` | `PAUSE` | `PAUSE` | Pauses between layers for inspection / `primetune` (deduplicated by `04_layer_pause.py`). |

---

## 5. Post-Processing Pipeline (`cement-printer-optimizer/orcaslicer/config.json`)

Single source of truth for the atomic scripts in `orcaslicer/scripts/`:

| Setting | Value | Derivation / Why |
|---|---|---|
| `max_segment_mm` | `30.0` mm | Splits long `G1` moves (which can span 1000+ mm) so live `M221` commands from `cement-printer` take effect within ~0.5 s at `60 mm/s` (verified `0.0027°` rounding jitter = zero Klipper slowdown). |
| `perimeter_zhop_mm` / `layer_zhop_mm` | `25.0` mm | Clears freshly printed 13–17 mm concrete layers during travels and before layer `PAUSE`; `02_z_hop.py` immediately emits `G1 F<prev>` after every Z move so Klipper's modal feedrate never drops to `20 mm/s` (the bug that previously slowed `3D Sols` outer walls by 3×). |
| `zhop_speed_mm_s` | `20.0` mm/s | Matches `printer.cfg` `max_z_velocity: 20`. |
| `max_z_mm` | `820.0` mm | Below `printer.cfg` `position_max: 838.531` with ~18 mm safety margin. |
| `max_accel_mm_s2` | `300.0` mm/s² | Safety ceiling matching `printer.cfg` `max_accel`. |
| `max_travel_speed_mm_s` | `90.0` mm/s | Gantry travel ceiling (further capped by `printer.cfg` `max_velocity: 60` on the machine). |
| `safe_area` | `[100, 3200, 2500, 3300]` | Bed zone reserved for `primetune` test lanes; checked against `part_bbox` + `40 mm` margin by `09_metadata.py`. |
