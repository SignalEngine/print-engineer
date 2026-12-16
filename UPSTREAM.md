# Upstream

print-engineer is a copy of the engineering checks of the model-forge skill, from the author's 3d-printing repository at
commit `be508f5`. The upstream copy stays the source of truth. There is no sync tool.

Copied: every module of model-forge `scripts/eng/` and `scripts/eng/parts/`, plus `slice_gate.py`,
`printer_catalog.py`, `printer_settings.py`, and the tests that need only shipped files.

Changed in the copy: it is a package with one command line; no message is sent anywhere; OrcaSlicer is searched for
instead of fixed; `--printer`, `orient`, `guide` and the join style note are new; a missing input or tool exits 2.
`hold.py` also accepts `tools`, `consumables` and `note` on an assembly step; only `guide` reads them.

Until 0.3 no limit or gap was changed. 0.3 changes two on purpose: `slide` and `rotate` loose limits 0.40 -> 0.45, and
`HEADROOM_MM` (CHANGELOG). Upstream model-forge still has 0.40. `tests/test_limits.py` compares every number in the judging modules with
`tests/upstream_limits.json`, a snapshot of the upstream judging modules.

Later port: the slicer sweep of upstream PR #73 (merge `4d5d970`): `slice_sweep.py`, slice_gate `--infill` and the
support grams line, the printable no-spans-while-blocks fix and slop `CONTACT_MM3`. The snapshot was of `4d5d970`; since 0.3 it is of this tree, so the test catches any further move.
