# 4. Seeing and measuring

Every camera gives a colour and a depth picture. An outline's pixels, with their depth, are points
on the surface the camera sees, so a measurement needs no guessing of heights - but only the
surfaces the cameras see are measured.

A good order of work:
1. **Look.** `robot.look('all', tile=True)` puts the three cameras side by side in one picture.
   `robot.look('left', grid=True)` draws a pixel grid. To read a pixel you will point at, enlarge
   the region around it: `robot.look('left', crop=(x0, y0, x1, y1), zoom=3)`; the labels on an
   enlarged picture are still full-picture pixels, so pass what you read as it is.
2. **Find.** `robot.find('left', 'red mug')` returns every instance, best first. The words find by
   appearance: "left", "second" or "nearest" do not pick an instance - choose among the masks by
   their centroids, or point at the one you mean: `robot.find('left', at=(412, 233))`. Points
   (`labels` 1 on it, 0 not on it) or a `box` separate touching things. A name that finds nothing
   or something else may be one `find` does not know: say what it looks like instead
   (`'brown oval food'`, `'clear plastic box'`) or point at it. Check outlines with
   `robot.look('left', masks=[m1, m2])` before acting on them.
3. **Measure.** `robot.measure('red mug')` outlines it in every camera that sees it and merges
   their points; `robot.measure(mask)` (or `('left', (x, y))`) starts from one outline and finds
   the same object in the other cameras. Words measure the best match and list the other matches
   with their positions: measure the one you mean by a Mask or a pixel.
4. **Measure again from close by** when it matters: before a grasp, and whenever the Thing says it
   was seen by one camera only. Seen from one side, the far half of an object is hidden, so its
   centre comes out toward the camera by up to half its depth and its footprint is too short. Bring
   the wrist camera 25-35 cm above it, pointing down (or in front of it, pointing at it), and
   `robot.measure(thing)`: the wrist view shows its top and outline.
5. **Check before committing** a motion near objects and fixtures: draw the target -
   `robot.look('wrist', marks=[('world', xyz, 'target')])` - or ask `robot.to_pixel(xyz, cam)`.

Fixtures (doors, handles, drawers, knobs, buttons, the counter) are measured the same way: name the
part (`'fridge door handle'`, `'stove knob'`) or point at it. `robot.to_world(cam, (x, y))` gives
the surface point at a pixel directly from the depth picture: handy for a handle, the edge of a
door, a spot on the counter or inside a cabinet.

Good to know:
- Everything reads the CURRENT pictures. `robot.memory` remembers the last VISUALLY measured
  coordinates, not hidden simulator object poses. After steps advance, `current_xyz` is None
  (shown as N/A in the cell feedback); `last_seen_xyz` and its observation step remain. N/A means
  not remeasured now, not necessarily invisible, absent or moved. `look`/`find` alone cannot
  confirm a new 3-D position: `robot.measure(thing)` measures it again.
- The left and right cameras ride on the base: after a drive they show the scene from the new
  place, and what was in view may be out of it. Positions stay in the start frame, so a Thing
  measured before the drive keeps its coordinates as long as nothing moved it.
- The robot's own pixels are left out of measurements. An object behind or under the arm is
  partly hidden: lift the arm or move it aside (or `robot.home()`) before measuring there. A held
  object measures badly; gripper geometry can help plan a carry, but is an estimate, not a new
  visual memory coordinate. After releasing or losing a grasp, look and remeasure before precise contact.
- Read the ⚠ and notes of every Thing before using it: few depth points, one view, other matches.
- See-through things (clear plastic boxes and lids, glass) do not show in the depth picture: their
  pixels carry the depth of what lies behind or under them, so they measure flat, at the height of
  the surface they stand on, and the Thing warns of it. Judge their walls and rim from the colour
  pictures: `robot.to_world(cam, (x, y), pair=(cam2, (x2, y2)))` triangulates a corner seen by two
  cameras.
- A mask is the best match for the words, not proof of identity: a low score, an odd place or a
  size that does not fit means it found something else. Kitchens hold many look-alike things
  (several cabinets, doors, drawers, bowls): check with `robot.look(cam, masks=[...])` that the
  outline is the one the instruction means.
- `robot.to_world(cam, (x, y))`: `mm per pixel` is how far a one-pixel slip moves the point; near
  an edge the depth may belong to what lies behind. With `z=0.95` it is where the pixel's ray
  meets the plane z = 0.95 (use it when you know the height). With `pair=(cam2, (x2, y2))` - the
  same point seen in a second camera - it triangulates and reports how far apart the two rays pass:
  more than about 5 mm means the two pixels are not the same point.
- `robot.image(cam)` and `robot.depth(cam)` give the raw pictures for your own analysis (colours,
  cv2, depth edges).

## Using position memory between substeps

Initialize it before moving with `robot.localize_initial`. For example (pixels must come from
YOUR initial pictures, not this example):
```python
print(robot.localize_initial([
    {"label": "source bread candidate", "role": "object", "visible": True,
     "cam": "left", "xy": [324, 88], "query": "brown bread"},
    {"label": "bread basket", "role": "destination", "visible": True,
     "cam": "right", "xy": [206, 314], "query": "wire basket"},
    {"label": "dining counter", "role": "destination", "visible": False,
     "reason": "not identifiable in the initial pictures"},
    {"label": "cabinet", "role": "fixture", "visible": False,
     "reason": "cannot yet identify which cabinet the instruction refers to"},
]))
```
Use distinct labels for distinct instances. A visible entry tries its selected pixel first,
then the visual query if needed; an unseen entry still gets a text search across cameras.
Report unresolved entries honestly; completion means every listed referent was attempted,
not that all were found. This scan uses the initial scene, adds no history pictures and cannot
be repeated after the robot moves. It does not automatically populate new objects later.

The initial list is the fixed position-memory directory. Choose ONE canonical name per
physical object; do not list “visible/current/front surface” variants or grasp points as
objects. Even unlocalized entries receive a memory_id and N/A. Optional aliases=[...] and
query are alternative visual names for that row, not additional objects.

For later measurements, use the initial canonical label or memory_id. Example:
`robot.measure(mask, memory_id="m1", label="confirmed strawberry")` updates m1 but its name
stays the initial name. Reusing its canonical label also updates m1 across new detections.
An ambiguous or unregistered alias needs an explicit memory_id; it never creates a row.
Do not add ad-hoc named surface points. `to_world` remains available for action geometry but
NEVER writes position memory, even if legacy label/role/memory_id arguments are supplied.
Use measure to update the estimated object centre.

Each request receives ONE latest text-only table (up to 12 entries): canonical name, last
estimated centre and observation step. A new observation replaces that object's old centre.
Keep similar objects as distinct entries in the initial list. Unknown objects may be inspected
with ordinary perception, but do not add extra memory names. Avoid printing the full table;
explicit printouts remain history. Full update events stay on disk without accumulating in
model requests. No memory pictures or automatic tracking are added.

These centres are approximate visual locations in the fixed start frame, solely for finding
objects again after moving or changing subtasks. N/A means no successful measurement yet;
without a fresh measurement retain the last centre. Reobserve before contact. A miss or a
release does not prove that an object moved, and an old centre is never a precise grasp or
placement endpoint. Do not replace a centre with the gripper pose or an arbitrary pixel point.
