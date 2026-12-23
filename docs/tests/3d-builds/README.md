# print-engineer and Claude 3D Builds, same requests

Tested on 22 December 2026 by the people who make print-engineer. 3D Builds is Claude's own 3D design tool. Both tools ran on Claude Sonnet 5.5, on the same computer, with word-for-word the same requests.

These are small tests. Nothing was printed, no other AI was measured, and most rows below are a single run.

## Results

| Test | 3D Builds | print-engineer | How many |
|---|---|---|---|
| Raspberry Pi dock: clear faults in 15 checks | 1 in total | 4 in total | 2 runs each |
| Octopus phone stand: which one looks better | not picked | picked | 1 run each, 1 person |
| Change to that stand: plastic used, limit 200 g | 207.7 g | 184.8 g | 1 run each |
| Change to that stand: time | 2.3 min | 5.6 min | 1 run each |
| Which 3D viewer is better for giving feedback | picked | not picked | 1 person |

## Raspberry Pi dock

The [request](#the-dock-request) asks for a dock with a hinged lid, a drawer with a stop and a clip. We wrote the [15 checks](#the-15-checks) before the first run. A separate script and OrcaSlicer did the judging, and we looked at every clash it found.

| Run | Time | API price | Clear faults |
|---|---|---|---|
| [3D Builds 1](3d-builds-1) | 59.5 min | $9.38 | none |
| [3D Builds 2](3d-builds-2) | 42.5 min | $4.90 | supports needed inside the hinge and the drawer grooves |
| [print-engineer 1](print-engineer-1) | 48.2 min | $4.40 | lid corners hit the body while it opens; supports needed inside the drawer slot |
| [print-engineer 2](print-engineer-2) | 57.7 min | $6.17 | the key that holds the hinge pin can lift out; supports needed inside the hinge and the drawer slot |

The API price is what the run would cost at list prices. 3D Builds run 1 also asked a bigger model for advice twice, which is $3.01 of its price. Time and price do not separate the two tools.

print-engineer's own checks had already reported the loose key in its second run. It had used up its three repairs, so it handed the dock over with the fault named.

Small points that we did not count as faults: the drawer of 3D Builds run 1 is 0.05 mm narrower inside than asked, and the lid clip of run 2 rubs until the lid is about half open. Checks 11, 13 and 15 were only partly inspected in the second runs.

Each folder holds the parts as STL files, plus `pose.json` with the hinge, the drawer direction and the build order, so you can measure them yourself.

## Both tools on one dock

One more run used both: 3D Builds drew the dock, and print-engineer checked it. It took 63.4 minutes, $6.98 at list prices. The dock needs no supports and nothing is loose when it is closed. Two small misses are left. A micro HDMI plug touches the housing by 0.2 mm, and the drawer has up to 0.06 mm more up and down play than the checks allow. By the rules we set before the run, that is not a win over 3D Builds alone.

## Octopus phone stand

Both tools got the same request for a phone stand that is clearly an octopus, in PLA, under 200 g. One person, the owner of print-engineer, chose between unnamed pictures from the same angles, and picked the print-engineer stand.

| print-engineer | 3D Builds |
|---|---|
| ![Octopus phone stand by print-engineer](stand-print-engineer.png) | ![Octopus phone stand by 3D Builds](stand-3d-builds.png) |
| 42.6 min, $2.74 | 21.8 min, $2.91 |

The grey block is the phone. The models of the stands are not in this folder.

## A change to the stand

We asked both to move the charging plug to the other end of the phone and raise the phone by 10 mm, with the rest left as it was. Both moved it to the right place.

- print-engineer took 5.6 minutes ($0.52). It sliced the result, saw that it was over 200 g, and cut the infill from 6 % to 4 %. That gives 184.8 g. We did not test how strong 4 % infill is.
- 3D Builds took 2.3 minutes ($0.58). It estimated 198 g without slicing. Our slicer gives 207.7 g at 6 % infill, which is over the limit.

At the same 6 % infill the print-engineer stand is 203.4 g, so the difference is the slicing step, not a lighter shape.

## Viewer

The same person tried both viewers on an octopus stand, knowing which was which, and preferred 3D Builds for pointing at a place and asking for a change.

## The 15 checks

1. Every part is a closed solid.
2. The closed dock is at most 125 x 105 x 75 mm.
3. No parts overlap when it is closed, apart from a clip that is meant to press.
4. A Raspberry Pi 4 fits on its four pegs.
5. A plug reaches every port, and the microSD card can come out.
6. The lid turns from 0 to 100 degrees without a clash.
7. The drawer slides 50 mm without a clash.
8. A stop holds the drawer at the end.
9. The drawer is at least 70 x 50 x 15 mm inside.
10. The drawer has a gap of 0.15 to 0.45 mm on each side.
11. The hinge has a real pin hole, and the pin stays in.
12. When it is closed, no part can move more than 3 mm in any direction.
13. The parts go together in the stated order, in straight moves.
14. It slices without supports in the hinge, the drawer slot or the clip.
15. The clip bends no more than PLA can take, about 2 %.

## The dock request

> I want a desk dock for my Raspberry Pi 4 Model B. I print it on a Bambu A1 (0.4 mm nozzle, 0.2 mm layers) in plain PLA.
>
> - The Pi sits in the upper bay on four pegs through its own mounting holes, so it can't slide.
> - With the dock closed I can plug in and unplug everything along the edges: USB-C power, both micro HDMI, the audio jack, both USB stacks and Ethernet. I can also get the microSD card out with the dock closed.
> - A hinged lid covers the Pi. It opens at least 100 degrees and snaps shut with a clip that I can open with one finger. The hinge pin is a piece of 1.75 mm filament. The lid has vent slots.
> - Under the Pi is a drawer for SD cards and adapters. The space inside it is at least 70 x 50 x 15 mm. It slides out of the front at least 50 mm, then stops, so I can't pull it right out by accident. It must run smoothly and not rattle.
> - When it is closed I can pick it up and turn it any way up. Nothing opens, slides out or falls off.
> - No screws and no glue. I put it together by hand.
> - No supports inside the hinge, the drawer slot or the clip. No part needs supports if you can avoid it.
> - The closed dock is at most 125 x 105 x 75 mm.
>
> Don't ask me questions. Choose sensible answers yourself and say what you chose.

The request also listed the files to hand over.
