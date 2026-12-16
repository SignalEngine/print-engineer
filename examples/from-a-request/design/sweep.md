# Slicer sweep

Printer: Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1. The sweep does not change print.json.

## box.stl

USE THIS: as print.json, supports none, infill 15%, 36.4 g, 1.32 h

| | Up (model axes) | Supports | Infill | Result | Support g | Total g | Hours | Reason it failed |
|---|---|---|---|---|---|---|---|---|
| winner | as print.json | none | 15% | PASS | 0.0 | 36.4 | 1.32 |  |
|  | as print.json | normal | 15% | PASS | 0.1 | 36.5 | 1.33 |  |
|  | as print.json | tree | 15% | PASS | 0.5 | 36.8 | 1.36 |  |
|  | flat face 3 down (2936.0 mm2) | tree | 15% | PASS | 14.8 | 50.6 | 2.69 |  |
|  | flat face 2 down (3660.3 mm2) | tree | 15% | PASS | 18.0 | 54.4 | 3.05 |  |
|  | flat face 3 down (2936.0 mm2) | normal | 15% | PASS | 24.8 | 60.7 | 2.18 |  |
|  | flat face 2 down (3660.3 mm2) | normal | 15% | PASS | 27.5 | 63.9 | 2.07 |  |
|  | flat face 2 down (3660.3 mm2) | none | 15% | FAIL | - | - | - | needs supports (slicer: 234 support areas) |
|  | flat face 3 down (2936.0 mm2) | none | 15% | FAIL | - | - | - | needs supports (slicer: 423 support areas) |

Winner at other infills:

| | Up (model axes) | Supports | Infill | Result | Support g | Total g | Hours | Reason it failed |
|---|---|---|---|---|---|---|---|---|
|  | as print.json | none | 15% | PASS | 0.0 | 36.4 | 1.32 |  |
|  | as print.json | none | 25% | PASS | 0.0 | 38.4 | 1.47 |  |
|  | as print.json | none | 40% | PASS | 0.0 | 41.0 | 1.64 |  |

## lid.stl

USE THIS: as print.json, supports none, infill 15%, 12.3 g, 0.47 h

| | Up (model axes) | Supports | Infill | Result | Support g | Total g | Hours | Reason it failed |
|---|---|---|---|---|---|---|---|---|
| winner | as print.json | none | 15% | PASS | 0.0 | 12.3 | 0.47 |  |
|  | as print.json | tree | 15% | PASS | 0.0 | 12.3 | 0.47 |  |
|  | as print.json | normal | 15% | PASS | 0.1 | 12.4 | 0.48 |  |
|  | flat face 3 down (240.0 mm2) | tree | 15% | PASS | 2.5 | 16.2 | 1.07 |  |
|  | flat face 3 down (240.0 mm2) | normal | 15% | PASS | 4.3 | 18.1 | 1.04 |  |
|  | flat face 2 down (3914.5 mm2) | normal | 15% | PASS | 5.5 | 17.8 | 0.67 |  |
|  | flat face 2 down (3914.5 mm2) | tree | 15% | PASS | 6.5 | 18.8 | 1.06 |  |
|  | flat face 2 down (3914.5 mm2) | none | 15% | FAIL | - | - | - | needs supports (slicer: 25 support areas) |
|  | flat face 3 down (240.0 mm2) | none | 15% | FAIL | - | - | - | needs supports (slicer: 324 support areas) |

Winner at other infills:

| | Up (model axes) | Supports | Infill | Result | Support g | Total g | Hours | Reason it failed |
|---|---|---|---|---|---|---|---|---|
|  | as print.json | none | 15% | PASS | 0.0 | 12.3 | 0.47 |  |
|  | as print.json | none | 25% | PASS | 0.0 | 13.1 | 0.50 |  |
|  | as print.json | none | 40% | PASS | 0.0 | 14.3 | 0.56 |  |

## plug.stl

USE THIS: as print.json, supports none, infill 15%, 0.1 g, 0.13 h

| | Up (model axes) | Supports | Infill | Result | Support g | Total g | Hours | Reason it failed |
|---|---|---|---|---|---|---|---|---|
| winner | as print.json | none | 15% | PASS | 0.0 | 0.1 | 0.13 |  |
|  | flat face 1 down (28.3 mm2) | none | 15% | PASS | 0.0 | 0.1 | 0.13 |  |
|  | as print.json | tree | 15% | PASS | 0.0 | 0.1 | 0.13 |  |
|  | flat face 1 down (28.3 mm2) | tree | 15% | PASS | 0.0 | 0.1 | 0.13 |  |
|  | as print.json | normal | 15% | PASS | 0.0 | 0.1 | 0.13 |  |
|  | flat face 1 down (28.3 mm2) | normal | 15% | PASS | 0.0 | 0.1 | 0.13 |  |
|  | flat face 3 down (0.2 mm2) | none | 15% | FAIL | - | - | - | bed contact 2 mm2 < 25 (default, revised after real prints); needs supports (slicer: 6 support areas) |
|  | flat face 3 down (0.2 mm2) | tree | 15% | FAIL | - | - | - | bed contact 2 mm2 < 25 (default, revised after real prints) |
|  | flat face 3 down (0.2 mm2) | normal | 15% | FAIL | - | - | - | bed contact 2 mm2 < 25 (default, revised after real prints) |

Winner at other infills:

| | Up (model axes) | Supports | Infill | Result | Support g | Total g | Hours | Reason it failed |
|---|---|---|---|---|---|---|---|---|
|  | as print.json | none | 15% | PASS | 0.0 | 0.1 | 0.13 |  |
|  | as print.json | none | 25% | PASS | 0.0 | 0.1 | 0.14 |  |
|  | as print.json | none | 40% | PASS | 0.0 | 0.1 | 0.14 |  |
