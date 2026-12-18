# Requirements, materials and layers

`requirements.json` sits in the engineering folder, beside `mates.json`. It says what the design must survive.
`print-engineer requirements <folder>` judges it and lists the materials; `check` repeats its `req` lines.
The numbers and their source links are in `print_engineer/references/materials.json`. This guide holds none of them.

## The form

Every key is required and no other key is allowed. Take each number from the user, a datasheet or a measurement, and
say which in `source`. Never invent one: ask.

- `consequence`: `"low"` (a nuisance), `"medium"` (it damages something) or `"high"` (refused). It sets the safety factor.
- `if_it_breaks`: one sentence on what happens when the part fails.
- `risks`: a list of the risk words below, `[]` when none applies.
- `material`: the material of every part that `part_materials` does not name. One of PLA, PETG, PETG-CF, ASA, ABS,
  PAHT-CF, TPU-95A.
- `part_materials`: an object from part name to material, `{}` for none. Use the exact names in `print.json` `"parts"`,
  or in `assembly.json` `"stock"`.
- `environment`: `max_temp_c` (the hottest the part gets, a number in degrees Celsius), `outdoor_sun` and `humid`
  (true or false), `source`.
- `motion`: `torque_nm`, `speed_rpm`, `travel_mm`, `cycles` (each a number or `"none"`), `source`.
- `loads`: `"none"`, or a list with one object per load: `part` (the exact name in `print.json`), `force_n` (newtons,
  above 0), `stress_axis` (see Layers), `source`. A row may add `check` (see `loads.md`) and then carries that
  check's keys instead; example:
  `{"part": "clip.stl", "check": "snap", "length_mm": 20, "thickness_mm": 1.5, "deflection_mm": 1.0, "repeated": false, "shape": "constant", "source": "user: drawing"}`.

```json
{"consequence": "low", "if_it_breaks": "the spool drops onto the printer bed", "risks": [],
 "material": "PETG-CF", "part_materials": {},
 "environment": {"max_temp_c": 60, "outdoor_sun": false, "humid": false, "source": "user: measured enclosure air"},
 "motion": {"torque_nm": "none", "speed_rpm": "none", "travel_mm": "none", "cycles": "none", "source": "user"},
 "loads": [{"part": "hook.stl", "force_n": 12.3, "stress_axis": "+x", "source": "user: 1.25 kg spool x 9.81"}]}
```

## The refusal

`consequence` `"high"`, or any of these risk words, is refused: `injury`, `fire`, `road`, `pressure`, `mains`, `child`,
`food`. Stop, do not draw, and tell the user what the line says:

> print-engineer does not design parts whose failure can injure someone, start a fire, or involve a road vehicle,
> pressure, mains power, a child or food; use a certified bought part

## Heat

Heat and strength numbers come from the named product's datasheet; a generic profile of the same polymer may differ.
A material whose only limit is the glass transition (Tg) gets a NOTE, never a PASS: heat under load is not proven.

The part temperature must be below the material's listed limit. No margin is added, because none is sourced.
Measure a motor surface or the air in an enclosure, or take it from the user. Never guess it.

## Layers

A print is weaker across its layers than along them. `stress_axis` is the direction in which the material is stretched,
in the design's axes: `"+x"`, `"-x"`, `"+y"`, `"-y"`, `"+z"`, `"-z"` or three numbers.

- A straight pull: the pull direction.
- A bending arm or hook: along its length.

Every load uses the across-layer value, because the slicer sweep may turn the part.

## Reading the output

Each `req layers` line gives the allowed stress. "stress not computed" means that nothing has shown the part is strong
enough: print the named test piece first. `CHOOSE` lines compare the materials and change no verdict.

## Material to the slicer

The material does not reach the slicer automatically yet. Tell the user which "Generic X @BBL A1" filament to pick:
the `req slicer` line names it.
