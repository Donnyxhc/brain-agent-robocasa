# PickPlaceToasterToCounter

## Judging
- Done when the slice rests on the plate (its centre over the plate) and the hand is well away
  from it, at once. Its pose and the toaster do not matter. Leave the lever alone: pushing it down
  lowers the slice into the toaster. It fired in the lift after the release (9 eps).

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

1. Localize the exposed bread slice, slot, destination plate and any cabinet over the toaster. Leave the toaster lever alone in this task.
2. Goto align fingers across the slice: overhead only if clear, otherwise an observed front/oblique pre-grasp under the cabinet. `robot.run_vla('pick up the bread', operation='pick')`.
3. Verify contact with the slice, inspect the completed VLA extraction along the slot and check co-motion before pulling back. Correct posture if the hand is wedged; do not drive while caught.
4. Goto carry to an aligned pre-place above the plate; `robot.run_vla('place the bread on the plate', operation='place')`. Inspect actual support and retreat. Historical grip widths are fallback diagnostics, not proof of a VLA grasp.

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

1. Priors: one slice stands in a slot of a toaster at the counter's back edge, its faces left and
   right; the plate is near the counter's front edge, not far to the side of the toaster.
2. Point at the brown strip in a slot: `m = robot.find(cam, at=(x, y))`, `robot.measure(m[0])`
   (9 eps). In a side picture, check for a wall cabinet over the toaster.
3. No cabinet over it: hover 11-12 cm above the slice's top, pitch 90, yaw 0, grip='open' (3 eps);
   measure again (its centre moved 1.3-3.1 cm, 5 eps); go down to 1-1.5 cm below its top; close;
   `robot.goto(by=(0, 0, 0.15))` (0.18-0.19 were refused, 2 eps).
4. Cabinet over it: pitch 90 was BLOCKED at every height (7 eps): skip it. Start 15-18 cm in front
   of the slice at its top's height, pitch 40, yaw 0, open; move straight forward to a grasp point
   1-2 cm below its top (4 eps); close only once the move arrived.
5. Going up from a tilted grasp was BLOCKED after 2-6 cm (6 eps). Turn the hand to pitch 25 there
   (10-25 worked; 0-5 were refused, 2 eps), then rise to 8-14 cm above the slice's top (6 eps).
6. Carry above the plate's centre at that height; turn to pitch 55-90 before lowering (lowers at
   pitch 25-40 were refused, 3 eps); lower to a grasp point 11-14 cm above the plate's top
   (9 eps); `robot.gripper('open')`; `robot.goto(by=(0, 0, 0.30))`.

### Historical native parameters
- Grip on the slice 1.8-2.5 cm; once clear of the slot it never slipped (9 eps).
- First reach under a cabinet: pitch 35-40 reached the slice at once (4 of 4 tries); pitch 60-70
  stopped 4-5 cm short or BLOCKED (5 of 7 tries).
- Forward drives at the start stopped on the counter after 1-6 cm (5 eps); skip them (1 ep).

### Historical native failures and fixes
- The failure: under a cabinet, two pitch-60 reaches stopped short, a pitch-80 descent was BLOCKED,
  and it closed there (4.1 cm); the lift wedged the fingers in the slot (gap to 1.9 cm, then they
  "opened only to" 3.2-5 cm). 16 moves BLOCKED (~260 steps) until a 6 cm sideways move and pitch
  20 freed it; later grasps slipped; out of steps (1 ep). Never close after a BLOCKED descent.
- Pitch-90 hovers and descents tried first under a cabinet cost 40-190 steps (7 eps), more with
  `robot.home()` and drives between them.

### Historical native step costs
- Horizon 600. Successes 176-343 (9 eps); the failure ran out at 562.
- No cabinet (3 eps, 176-194): hover 29-35, down 16-17, close 10, lift 23-37, carry 35-37,
  lower 24-27, open 14, lift until success 14.
- Cabinet (6 eps, 260-343): pitch-90 tries 40-190, tilted reach 20-45, close 10, blocked lift
  10-15, turn and rise 20-35, carry 24-35, turn and lower 20-40, open and lift 28-53.
