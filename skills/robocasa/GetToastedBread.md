# GetToastedBread

## Judging
- First toast it: press its half's lever right down to the bottom with the slice in; the toaster
  then holds the lever down for a while, till it pops up.
- Once it has popped up, the slice on the plate, well inside its rim, let go, the hand well away
  from it.
- Clue: while on, the slice sinks till its top is about level with the toaster's top; still well
  out right after the press = not started. Still running at the end: off the plate, or the hand
  still near it.

## Feat first-attempt flow

Before motion, complete robot.localize_initial for the instruction objects, destinations
and operated fixtures. Reuse their canonical memory IDs; last_seen positions guide search,
not contact: remeasure close and update the same entry after movement.
Follow the feat preparation/handoff rules: fresh close measurements, aligned wrist AND
finger approach, one short concrete English subtask per VLA call, then fresh observation.
Monitor applies only to movable-object pick/rim_pick and place, never arc/push_arc fixtures.
Let VLA finish settled closure AND short extraction inside run_vla; grasp_review requires
RGB target identity/co-motion and support-clearance evidence. Inspect, then goto/drive carries;
do not add a routine second extraction. A cap/capture candidate is not verified grasp.
Before place, GPT checks the actual hold and aligned support; no oracle empty-hand guard.
Approved release completes logged stationary opening; release_review still requires GPT to
inspect release/support before retreat. No post-release or continuous loss Monitor.
Do not switch a door/fixture to native arc merely because its fingers closed or opened.

1. Localize slice, the correct toaster lever and destination plate. Native straight pressing of the lever and wait/look checks remain appropriate: verify the slice sinks, then pops up before grasping.
2. Inspect overhead cabinet clearance. Goto align the fingers across the exposed slice from a clear front/oblique approach when overhead space is blocked.
3. `robot.run_vla('pick up the toasted bread', operation='pick')`. Verify contact with the slice; VLA extraction along the slot, then confirm it follows before pulling back or driving.
4. Goto/drive carry to an aligned pre-place above the plate; `robot.run_vla('place the bread on the plate', operation='place')`. Inspect support inside the rim and retreat. Do not confuse a lever press with a hinged push_arc stage.

## Native geometric fallback and historical evidence

This section is the original NATIVE-tool recipe, not the first-attempt feat plan.
For pick/place/arc/push_arc/rim_pick stages, use it only after an inspected failed or
unproductive VLA attempt and a deliberate geometry/contact correction. Do not chain a VLA
call and this fallback in one unobserved cell. Native navigation, straight drawer/rack
motion, button pressing and task-specific strokes may still be used directly as stated above.
The counts, success rates and step costs below are historical native/scripted evidence,
NOT VLA measurements or guarantees. Recompute targets from current observations; old
scene coordinates and grip thresholds are not universal. Current benchmark instructions
and feat safety/review rules take precedence over historical recovery advice.

### Native recipe

1. Priors: the robot faces the toaster; the slice stands in a front-back slot; `measure` gave it
   1.2-2 cm thick (10 eps), 6-9 cm of it above the slot (6 eps). On a two-lever toaster press the
   lever on its half. The plate (`measure`: 17-23 cm across, 10 eps) is at the stools' edge of
   the dining counter, maybe far away.
2. Press: measure 'toaster lever' (a small tab on the front face, ~2 cm below the top, 1 ep). Use
   the fingertips from in front (untested): closed hand, pitch 45, yaw 0, grasp point ~1 cm above
   and ~1 cm in front of the tab's top; then `robot.goto(by=(0, 0, -0.07))`. Lift off; measure
   the slice: its top should drop to about the toaster's top.
3. Down: use the wait (untested): note `robot.state()`, find the plate (turn, look), come
   back with `robot.drive(to=(x, y), heading=h)`; else `robot.wait(...)` in chunks, with looks.
   If the slice is not back up afterwards, lift the tab from below (untested).
4. Grasp from in front, not from above: pitch 15, yaw 0, roll 0, grasp point ~3 cm below the
   slice's top; close; holding 2-3 cm.
5. Lift straight up 18 cm before any other move; hand in; `robot.drive(forward=-0.45)`; turn at
   most 90 degrees per drive call (untested), checking holding after each.
6. Over the plate's centre, lower until the slice's bottom is ~1 cm above it; open; up 0.3 m.

### Historical native parameters
- Pitch-90 hovers 12-21 cm above the slice: BLOCKED 5 times (likely the wall cabinet above) (1 ep).
- Pitch 45, yaw 0, 2-2.4 cm below the slice's top: 2.2-2.5 cm, but the lift stopped after 6 cm
  and it slipped as the hand moved back (2/2).
- Pitch 15, yaw 0, 2.9 cm below the top of a half-raised slice: 2.9 cm (2.2 after the lift);
  held through an 18 cm lift, a 20 cm move back and `drive(forward=-0.45)` (1 ep).

### Historical native failures and fixes
- A press from above (closed hand, pitch 90, yaw 0) stopped 3.2 cm down, the hand's body on the
  toaster's top edge (picture); the toaster never started (1 ep). Press with the fingertips.
- `robot.drive(turn=160)` with the slice in hand dropped it on the floor, out of reach (1 ep).
- Pulling it back while still in the slot slipped it (2 times): lift clear first.

### Historical native step costs
- Horizon 3000. 1 ep stuck at 1168, toaster never on. Plan ~1500: press 150, the wait (find the
  plate meanwhile), grasp and lift 150, drive 400, place 150.
