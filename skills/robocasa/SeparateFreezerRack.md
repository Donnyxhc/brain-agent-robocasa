# SeparateFreezerRack
## Judging
- Done when the vegetable tray is on the HIGHEST freezer shelf, the meat tray on the one right
  below, the items still in their trays, and the hand well away from both trays, at once.
- The door starts open. Pushed shut, it was never back open in time: handle
  pulls slipped, 800+ steps lost (11 eps). A tray or item on the floor is lost (17 eps).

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

1. Localize both loaded trays, their near walls, the top two freezer shelves and open-door/bin clearance. Scout empty-handed outside the door sweep; keep the door open.
2. Goto align to the meat tray's visible near short wall, one finger inside and one outside, clear of the food. `robot.run_vla('pick up the meat tray', operation='rim_pick')`. Verify tray identity, contents and short VLA extraction.
3. Goto/drive carry with the full tray clear of handles and door bins. Adjust orientation only in observed free space; goto a pre-place outside the SECOND-highest shelf opening with adequate full-tray clearance.
4. VLA place the meat tray on that shelf, inspect support with food still inside, then withdraw along the clear entry route. Repeat with the vegetable tray to the HIGHEST shelf.
5. Gap-change or contact loss requires fresh inspection; a loaded tray placed short of the shelf lip is not supported. Fixed-angle, depth and release numbers below are native fallback evidence, not a VLA placement guarantee.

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

1. Scout empty-handed, arm home: back ~0.9 m BEFORE sliding to face the opening (prior tool); slid
   at 0.5 m back, it swept the open door shut (2 eps). Read the top two shelves' heights and front
   edges, the opening's sides, the open door's bins and free end, closed fronts' handles (2 eps).
2. Grasp the meat tray on its near short wall (below), never the measured centre: that closed on
   the food or slipped (2 eps). Lift 6-9 cm, hand 0.22-0.26 m ahead of the base (2 eps).
3. Carry: back until the far end (hand + tray length) is 13 cm or more before the closed fronts
   (handles stand 6-9 cm proud) and outside the open door's free end: ~0.9 m (2 eps); at 0.3-0.5 m
   it hit a handle or swept the door shut (6 eps). Slide at one heading, no turns, until the base is
   0.15-0.2 m off the opening's centre line AWAY from the door, the hand mid free width (2 eps).
4. Tilt there, still far back (2 eps): pitch 60, yaw = the heading, roll = heading minus the grasp
   yaw (-90 after a grasp at heading+90); grasp point 6 cm above the shelf, 0.28-0.40 m ahead of
   the base; dry_run first, else pitch 68 or 52 (prior tool). Tilted by the fronts: hit bins (1 ep).
5. Drive the BASE straight in, arm fixed, in two legs of 0.31-0.38 m with a look between, until
   the grasp point is 3.5 cm before the shelf's front edge (2 eps, 4 trays). BLOCKED 10 cm or more
   short: back 5 cm, look, shift 2-3 cm away from what touched, retry once (prior tool).
6. Release (2 eps, 4 trays): lower at speed=0.06-0.08 to 1.3-4 cm above the shelf, open;
   `robot.goto(by=...)` up 6.5 cm and 1.2 cm forward, then up 8 cm, 3 cm forward; back 0.4 m.
7. `robot.home()`, back to ~0.9 m, slide, forward to the counter; then the vegetable tray (2 eps).
### Historical native parameters
- Grasp (27 eps held): pitch 90, yaw heading+90 (fingers close front-to-back) on the near short
  wall's middle; grip=0.9 from 10 cm above; down to 3-3.5 cm above `.on_z`; close: 0.7-3.0 cm.
  A gap shrinking 0.6-1.4 cm on the lift right after the close still held (2 eps). A descent ending
  10 mm+ off, even `.ok`: do not close (1 of 9 placed, 7 eps); go 3 cm along the wall (prior tool).
- Held trays droop 6-26 deg far end down: tilted 8 deg the tray caught the shelf front, 30 deg went
  in (prior tool). A tilt 0.24 m ahead of the base was out of reach (1 ep).
- Top two shelves 29-38 cm apart (5 eps); one freezer's second was glass, 0.65 m below the top
  (1 ep): there stand up to 7 cm nearer the middle, the low elbow met the handle (prior tool).
  Glass reads as nothing in depth: `robot.to_world` with `pair=` on its front edge (2 eps).
### Historical native failures and fixes
- A gap-change note in a carry, tilt or drive: the tray hit something and turned; moving on lost
  it (5 eps). Stop, back 5-10 cm, look; askew: back to the counter, set down, regrasp (untested).
- Backing BLOCKED short of ~0.9 m: forward 5 cm, slide; still BLOCKED, 5 cm more (prior tool). The
  slide went through only 0.12-0.2 m forward (3 eps); there the far end met the closed handle
  (3 eps): slide in legs of 0.3 m or less, a look after each (12 eps; 9 still got a gap note).
- A level hand pushed in by the arm: BLOCKED again and again, then it fell (5 eps).
### Historical native step costs
- Horizon 2400, 100 replies. Successes 1275-1392 steps, 27 replies (2 eps): scout 260-390; per
  tray grasp 75-90, carry 130-150, tilt and drive in 75-95, release 75-95; return, regrasp ~310.
