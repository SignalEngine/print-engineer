# Research before drawing

Use this step for a big or unfamiliar request: a new mechanism, a bought part missing from the registry, or anything that moves under power. Small, simple requests skip it.

## Evidence rules

A post tells you what its author says, not whether the claim is true. Call a pattern only when at least three people report it. Mark claims as KNOW (directly supported by a source) or INFER (your conclusion from the evidence).

Search in two rounds. Round 1 is broad: search for proven designs and ways to solve the problem. Round 2 searches the names round 1 surfaced and adds 2-3 queries that look for an opposing view or failure. If `/last30days` is installed, run it first to see what makers are saying.

Find at least five proven designs. Search GitHub, Printables and MakerWorld. Record the link, how each design works, and what to copy or avoid.

## Choose an approach

Present 2-3 approaches and let the user choose before drawing. Include cost and trade-offs for each. Do not select one for the user.

| Approach | How it works | Cost | Trade-offs |
|---|---|---|---|
| 1 | | | |
| 2 | | | |
| 3 | | | |

Chosen approach: **[user's choice]**

Why: [user's reason, if given]

## Bought parts

Use a datasheet or STEP model for every bought-part size. Add its source and reference with `print-engineer bought add <name> --size X Y Z --source datasheet|step --ref <url>`. If no source gives a size, ask the user to measure it and record the measurement with `--source caliper --ref "measured YYYY-MM-DD"`. Never guess a size.

## Research record skeleton

Copy this section into `<design folder>/research.md` and fill it in before drawing.

### Prior art

| Design | Link | How it works | Copy / avoid |
|---|---|---|---|
| 1 | | | |
| 2 | | | |
| 3 | | | |
| 4 | | | |
| 5 | | | |

### Chosen approach

[Record the user's choice and the cost/trade-offs discussed.]

### Bought parts

| Part | Size (mm) | Source type | Reference |
|---|---:|---|---|

### Sums

Write each input and its source. For torque, convert arm length to cm and mass to kg, then compare required torque with the lowest sourced stall figure when sources disagree.

Example: an SG90 datasheet reports 1.8 kgf·cm and 1.2 kg·cm stall torque at 4.8 V. Use the lower figure, 1.2 kg·cm. A 50 g arm with its centre of mass 80 mm from the axis needs `0.05 kg × 8 cm = 0.4 kg·cm`; the margin is `1.2 / 0.4 = 3.0×`. Sources: [SG90 datasheet](https://www.friendlywire.com/projects/ne555-servo-safe/SG90-datasheet.pdf) for both torque values; request measurements for arm mass and centre-of-mass distance.

[Add the relevant calculation, show units, and name the source of every input.]

### Test piece first

[Name the one joint or mechanism piece to print and check before drawing the complete design.]
