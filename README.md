# print-engineer

Checks that a 3D-printed assembly fits, holds, moves and prints, before you print it.

![A printed robot torso with its drawer pulled out](docs/images/hero.png)

## What it catches that others don't

Most mesh checks look at the perfect CAD shape. These four look at the printed part and the built assembly.

- **Fit at printed size.** Every joint is measured with the printer's error added and removed.
  Why: a clamp was loose in the hand while its CAD check passed. A 2.0 mm hole seized on a 1.75 mm filament pin; 2.3 mm turns.
- **Hold with the covers off.** Every part is pushed in six directions, at the last step and with covers removed.
  Why: a test piece fell apart in the hand. Its parts were held only by the cover.
- **Real slicer supports.** Each part is sliced by OrcaSlicer, and support blocks are counted.
  Why: a bag holder printed with no supports turned to spaghetti. Its closed end was a 46 mm roof over a hollow tube.
- **Bought-part keep-outs.** A board, servo or plug has a size with a named source, and printed parts may not enter
  the space its plug needs. We have no failed print to show for this one: it exists because sizes were being guessed.

## 60-second quick start

You need Python 3.12 or newer and git.

```
git clone https://github.com/SignalEngine/print-engineer
cd print-engineer
./install.sh
bash examples/drawer-rattle/run.sh
```

`install.sh` makes `.venv`, installs the checks into it and links the Claude Code skill into `~/.claude/skills/`.
In Claude Code, ask: "check my print assembly in this folder".

| Command | What it does |
|---|---|
| `print-engineer check <folder>` | fit, hold, stack-up and motion |
| `print-engineer printable <folder>` | slices every part (needs OrcaSlicer) |
| `print-engineer orient <part.stl>` | ranks six ways up; `--write` saves the best |
| `print-engineer guide <folder>` | writes assembly steps and an animation (needs f3d and ffmpeg) |
| `print-engineer probe <folder>` | reports meshes, joints and free directions |
| `print-engineer view <folder>` | writes an animated `view.glb` and prints a viewer link |
| `print-engineer doctor` | says which tools are installed |

The program is `.venv/bin/print-engineer`. Exit code 0 is a pass, 1 is a failed check, 2 is a setup or input problem.

## What you need to install

You do not need a CAD program from us: use build123d, OpenSCAD, text-to-cad or any tool that exports STL.
`./install.sh --check` and `print-engineer doctor` print one line per row.

| Tool | Needed? | For | Linux | macOS | Windows | If it is missing |
|---|---|---|---|---|---|---|
| Python 3.12 and packages | required | runs everything: trimesh, manifold3d, numpy, scipy, shapely, build123d, networkx, rtree, lxml, listed in `pyproject.toml` | `sudo apt install python3.12 python3.12-venv git`, then `./install.sh` | `brew install python@3.12`, then `./install.sh` | `winget install Python.Python.3.12`, then `./install.sh` in WSL | nothing runs |
| embreex | required | the wall thickness check | installed by `./install.sh` | installed by `./install.sh` | installed by `./install.sh` | every wall thickness row FAILs |
| OrcaSlicer | optional | `printable` and `orient` | [releases](https://github.com/SoftFever/OrcaSlicer/releases) | [releases](https://github.com/SoftFever/OrcaSlicer/releases) (paths untested) | [releases](https://github.com/SoftFever/OrcaSlicer/releases) | printable and orient exit 2; check still works |
| xvfb-run | optional | a hidden screen for slicing and pictures on a server | `sudo apt install xvfb` | not needed | not needed | on a Linux server without a screen, slicing and guide pictures fail |
| f3d | optional | pictures for the guide | `sudo apt install f3d` | `brew install f3d` | [f3d.app](https://f3d.app) | guide exits 2 |
| ffmpeg | optional | the guide animation | `sudo apt install ffmpeg` | `brew install ffmpeg` | `winget install Gyan.FFmpeg` | guide exits 2 |
| OpenSCAD | optional | re-exporting the openscad-box example | `sudo apt install openscad` | `brew install --cask openscad` | [openscad.org](https://openscad.org/downloads.html) | only the openscad-box example cannot be re-exported |
| cad viewer | optional | the animated viewer: the `cad` program of [text-to-cad](https://github.com/earthtojake/text-to-cad); `view` runs `cad server start` | follow the text-to-cad README | follow the text-to-cad README | follow the text-to-cad README | check prints VIEW skipped; view writes view.glb and exits 2 |
| remote viewing | optional | opening the viewer link on a phone: see below | [Tailscale](https://tailscale.com/download) | [Tailscale](https://tailscale.com/download) | [Tailscale](https://tailscale.com/download) | the viewer link opens on this machine only |
| Node.js | tests only | runs the viewer file validator | `sudo apt install nodejs npm` | `brew install node` | `winget install OpenJS.NodeJS` | the viewer file validation tests are skipped |
| gltf-validator | tests only | validates `view.glb` | `npm i --prefix ~/.cache/gltf-validator gltf-validator` | `npm i --prefix ~/.cache/gltf-validator gltf-validator` | `npm i --prefix ~/.cache/gltf-validator gltf-validator` | the viewer file validation tests are skipped |

### Viewing from your phone

`print-engineer view <folder>` prints a link that opens on the same machine. To open it elsewhere:

1. Run the relay. Use the host and port of the printed link for `--viewer`.
   `python3 tools/viewer_relay.py --listen 127.0.0.1:3246 --viewer 127.0.0.1:3245`
2. Share the relay on your private network: `tailscale serve --bg --https=8449 http://127.0.0.1:3246`
3. Set `VIEWER_PUBLIC_URL=https://<your-machine>.<your-tailnet>.ts.net:8449`.

Security: the viewer normally refuses other host names, and the relay removes that check. After that, the long code in
the link is the only lock. Keep it on a private network. Do not put it on the open internet.

### Environment variables

| Variable | Default | What it does |
|---|---|---|
| `ORCA_SLICER` | `orca-slicer` on PATH, then the macOS app | the OrcaSlicer program (`--orca` sets it) |
| `ORCA_PROFILES` | `resources/profiles` next to the program | OrcaSlicer printer profiles |
| `CAD_BIN` | `cad` | the viewer program |
| `VIEWER_PUBLIC_URL` | unset | replaces the scheme, host and port of the viewer link |
| `ENG_VIEW` | on | `0` stops `check` from writing `view.glb` and printing a link |
| `GLTF_VALIDATOR_DIR` | `~/.cache/gltf-validator` | where the validator is installed |
| `DISPLAY` | set by your desktop | without it on Linux, pictures run under `xvfb-run` |
| `PE` | `.venv/bin/print-engineer` | the program the example `run.sh` scripts call |

Flatpak OrcaSlicer is not supported.

## Examples

Each folder has a broken design (`before`), a fixed one (`after`) and the exact output (`expected.txt`).
Red marks the part that fails.

### A drawer that rattles

| Before | After |
|---|---|
| ![drawer, failing](docs/images/drawer-rattle-before.png) | ![drawer, passing](docs/images/drawer-rattle-after.png) |

The click pocket is too long, so the closed drawer has 0.80 mm of play. The limit is 0.40 mm.

```
== before
FAIL torso.stl~drawer.stl slide/PLA gap=0.3 tight=0.2 loose=0.797 limits=[0.05, 0.4] (FDM design rules: free sliding fit 0.25-0.3 per side)
PASS torso.stl~foot_r.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS torso.stl~foot_l.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_r.stl~lid_r0.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_r.stl~lid_r1.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_l.stl~lid_l0.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_l.stl~lid_l1.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS sweep drawer.stl worst_at=1.25 depth=0.2 strain=0.18% limit=1.0%
FAIL: 6/7 checks passed, 0/12 hold rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 1
== after
PASS torso.stl~drawer.stl slide/PLA gap=0.07 tight=0.147 loose=0.4 limits=[0.05, 0.4] (FDM design rules: free sliding fit 0.25-0.3 per side)
PASS torso.stl~foot_r.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS torso.stl~foot_l.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_r.stl~lid_r0.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_r.stl~lid_r1.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_l.stl~lid_l0.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_l.stl~lid_l1.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS sweep drawer.stl worst_at=0.25 depth=0.2 strain=0.18% limit=1.0%
PASS: 7/7 checks passed, 0/12 hold rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 0
```

### A pin with nothing trapping it

| Before | After |
|---|---|
| ![pin that can lift out](docs/images/falls-apart-before.png) | ![pin trapped by the part above](docs/images/falls-apart-after.png) |

The pin sits in a blind hole. Without the part glued on top, it falls out.

```
== before
PASS pin.stl~base.stl rotate/PETG-CF gap=0.275 tight=0.176 loose=0.376 limits=[0.05, 0.4] (A1 test strip 2026-12-03: 2.3 hole for a 1.75 filament pin (2.0 seized))
FAIL hold step=2 pin.stl +z travel=None held_by=[]
FAIL hold step=covers_off pin.stl +z travel=None held_by=[]
FAIL: 1/1 checks passed, 2/12 hold rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 1
== after
PASS pin.stl~base.stl rotate/PETG-CF gap=0.275 tight=0.176 loose=0.376 limits=[0.05, 0.4] (A1 test strip 2026-12-03: 2.3 hole for a 1.75 filament pin (2.0 seized))
PASS part.stl~base.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS: 2/2 checks passed, 0/13 hold rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 0
```

### A sliding-lid box made in OpenSCAD

| Before | After |
|---|---|
| ![lid too tight](docs/images/openscad-box-before.png) | ![lid with the gap from the fit table](docs/images/openscad-box-after.png) |

The broken lid is 0.28 mm too wide on each side. The fixed lid uses the 0.3 mm sliding gap from the fit table.

```
== before
FAIL box.stl~lid.stl slide/PLA gap=0.0 tight=-0.08 loose=0.252 limits=[0.05, 0.4] (FDM design rules: free sliding fit 0.25-0.3 per side)
PASS sweep lid.stl worst_at=None depth=None strain=None% limit=None%
FAIL: 0/1 checks passed, 0/12 hold rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 1
== after
PASS box.stl~lid.stl slide/PLA gap=0.198 tight=0.192 loose=0.394 limits=[0.05, 0.4] (FDM design rules: free sliding fit 0.25-0.3 per side)
PASS sweep lid.stl worst_at=None depth=None strain=None% limit=None%
PASS: 1/1 checks passed, 0/12 hold rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 0
```

With OrcaSlicer installed:

```
.venv/bin/print-engineer printable examples/openscad-box/after
```

```
printer: Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1
PASS box.stl support_blocks=0 bed_contact=2400 mm2
PASS lid.stl support_blocks=0 bed_contact=2064 mm2
PASS wall box.stl thin=0 min=1.5 at [20.0, -4.35, 20.27] counted=19104 no_hit=0
PASS wall lid.stl thin=0 min=2.4 at [-17.52, -2.8, 19.1] counted=20000 no_hit=0
PASS: 2/2 parts printable
```

```
.venv/bin/print-engineer orient examples/openscad-box/after/lid.stl
```

```
printer: Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1
up  result  support_blocks  bed_contact_mm2  height_mm
-z  PASS    0               2064             3.4
+y  PASS    0               87               56.7
+z  FAIL    4               24               3.4  bed contact 24 mm2 < 25 (default, revised after real prints); needs supports (4 tree / 4 bridges-free blocks)
-y  FAIL    28              87               56.7  needs supports (28 tree / 21 bridges-free blocks)
+x  FAIL    70              136              36.4  needs supports (70 tree / 51 bridges-free blocks)
-x  FAIL    70              136              36.4  needs supports (70 tree / 51 bridges-free blocks)
print.json: {"lid.stl": {"up": [0, 0, -1]}}
```

`--printer "Prusa MK4"` (a name from OrcaSlicer's catalog) or `--printer my-project.3mf` slices for your printer.
Without it the slice is for a Bambu Lab A1 with generic PLA.

## Assembly guide

`print-engineer guide <folder>` writes `guide/guide.md`, one picture per step, `assembly.gif` and `assembly.mp4`.
This is the drawer example ([its guide](examples/drawer-rattle/after/guide/guide.md)):

![The drawer being assembled](examples/drawer-rattle/after/guide/assembly.gif)

A part goes in the opposite way to a direction it can leave by. A part with a `motion` entry slides in along that axis,
from the end of its travel. A flexing tab is not animated: the drawer's click is not shown.
A step in `assembly.json` may add `"tools"`, `"consumables"` (lists of text) and `"note"` (text).

## Describing your own assembly

Make one folder with an STL per part. Export every part in the same, assembled position. Add four small files.

`mates.json`: the pairs that touch.

```json
[{"a": "box.stl", "b": "lid.stl", "kind": "slide", "material": "PLA"}]
```

`kind` is `glue`, `slide`, `rotate`, `pivot-hold`, `print-in-place` or `snap`.

`assembly.json`: the build order. Each step except the last says which way is down.

```json
{"steps": [{"add": ["box.stl"], "down": "-z"}, {"add": ["lid.stl"]}],
 "fixed": ["box.stl"],
 "motion": {"lid.stl": {"axis": "y", "travel": 45, "sign": -1}}}
```

`glued` lists pairs that are glued, `covers` lists parts that come off, `chains` limits stacked play.
A bought part is placed like this:

```json
{"add": [{"part": "bought:sg90", "pos": [0, 0, 10], "rot": [0, 0, 90]}], "down": "-z"}
```

`print.json`: which direction of each part points up on the printer bed.

```json
{"parts": {"box.stl": {"up": [0, 0, 1]}, "lid.stl": {"up": [0, 0, -1]}}}
```

`print-engineer.json`: how your parts join. The skill asks this once.

```json
{"join": "glue"}
```

`clip`, `insert`, `glue` or `screw`. One joint may differ: add `"join"` and `"why"` to its row in `mates.json`.

## Works after any CAD tool

The checks read STL files, so the CAD tool does not matter: OpenSCAD, build123d, text-to-cad, or an STL export from
Fusion. Export each part in the assembled position.

## Known limits

- It does not check that a part can be put in. A design can pass `check` and still be impossible to assemble.
- The `"why"` of a joint that differs from the saved style is asked for, but not enforced.
- Heat-set inserts and screws have no proven size yet. `check` prints a note and does not check those joints.
- The fit table is small: mostly PLA. A missing joint and material pair is a FAIL, not a guess.
- Parts are pushed along x, y and z, not along diagonals.
- Strength is only checked as bending strain of clips and flexing tabs.
- The bought-part list holds seven parts, and only one has a plug keep-out.
- Slicer results can change with the OrcaSlicer version.
- Linux is tested. The macOS OrcaSlicer paths are written but untested. Windows is untested.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE). In plain words: you may use, change and share this for any
non-commercial purpose. You may not use it to make money. The licence file is what counts.

## Credits

To be filled in before release.
