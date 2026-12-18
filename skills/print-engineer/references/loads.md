# Load checks

A `loads` row in `requirements.json` with a `check` key is computed by `print_engineer/loads.py`. Units: N, mm, MPa,
`torque_nm` in N m. `requirements` and `check` print the result as a `load` line.

**Sourced allowable.** The base number is read in a cited source: a row of `references/load-rows.json` or a
`materials.json` value. Derating factors (the safety factor, Bayer's 0.7 and 0.6, `materials.Z_DEFAULT`) may be INFER;
the text names them. With no base number the line is `test piece required: <coupon>` (a NOTE), never a guessed pass.
A row may give `allowable` + `allowable_source` (your coupon result): it ALWAYS wins over a proven part and over every table row,
and a demand above it is a FAIL that names "your coupon". Give both fields or neither. The unit of `allowable`, per check:
snap: strain % (`allowable_pct` on a snap mate); beam, pin, torsion: MPa; buckling: the strut's failing load in N;
gear: tooth root stress in MPa (not a load in N); bush: PV limit in MPa m/s.
A coupon cannot be given where loads.py has no formula, and the row is refused with one line: creep, torsion d-flat,
torsion rect when a/b is not 1, 1.5 or 2, and `allowable_pct` on a force-only snap mate.
A pin row uses the MDPI strengths only when the part's `infill` in `print.json` equals the specimen's 100%; otherwise it is a test piece NOTE.

Every row has `part`, `check`, `source`; optional `layers` (`along` or `across`, default `across`; `along` is your claim, it
is not checked against the export orientation), `allowable`, `allowable_source`.

| check | keys | formula and source | allowed value | safety factor | fails by | coupon |
|---|---|---|---|---|---|---|
| snap | length_mm, thickness_mm, deflection_mm, repeated, shape (constant or tapered) | F10 Bayer cantilever strain | yield strain row x 0.7 (x 0.6 repeated); PETG and ASA along only | none | root crack | snap strip |
| beam | length_mm, width_mm, thickness_mm, force_n | F5 bending stress | `materials.json` XY or Z MPa | yes | bending crack at the root | standing-hook pull |
| pin | pin_d_mm, wall_mm, width_mm, edge_mm, force_n, pin (steel or printed) | F4 bearing; MDPI Polymers 15(7):1660 | PLA or ABS row at the highest (W/D, e/D) pair the part reaches; no interpolation | yes | bearing crush; net-tension when e/D < 3 | pin coupon (W/D 6, e/D 3) |
| buckling | length_mm, end, section (rect), force_n, width_mm, thickness_mm | F27 Euler, LibreTexts Ex 15.1 | smaller of Euler load and crush | yes | buckling or yield (crush) | compression test of the real strut |
| torsion | torque_nm, section (rect: width_mm, thickness_mm; round: d_mm; d-flat: d_mm) | F14 Roark, a/b 1, 1.5, 2 only | your coupon only | yes | layer shear | torque coupon |
| gear | teeth, module_mm, face_mm, torque_nm, rpm; lewis_y + lewis_y_source | F19 Lewis, KSU Ex 14-1 | your coupon only | yes | tooth root bending | gear tooth break coupon |
| bush | bore_mm, length_mm, force_n, rpm, bush (printed or iglidur-G) | F6 PV | iglidur G 0.42 MPa m/s (maker, dry) | none | wear (PV) | wear coupon |
| creep | force_n | none | none | none | creep | hang test: 1 week, measure the sag |

Example:
`{"part": "clip.stl", "check": "snap", "length_mm": 20, "thickness_mm": 1.5, "deflection_mm": 1.0, "layers": "along", "repeated": false, "shape": "constant", "source": "user: drawing"}`

Snap mates (`mates.json`) use the same formula through `loads.snap_mate`; a mate may add `shape`, `allowable_pct`, `allowable_source`.

Known limits: the snap force P and the mating force W are oracle-tested, not printed; a steel pin's own shear is printed but not judged;
no angle of twist; no interpolation between table rows; creep is never computed.
