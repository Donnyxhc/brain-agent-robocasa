"""Episode-local memory of visual measurements, never simulator object poses.

Coordinates stay in RoboCasa's fixed start frame. A measurement is current only at
its observation step; motion invalidates freshness, not the last observed position.
Carry extrapolation in DepthScene is deliberately not read here.
"""

from __future__ import annotations

import copy
import math
import re

from ...errors import Refused
from .canonical_targets import CanonicalTargets

ROLES = {"object", "destination", "fixture", "obstacle"}
STOP_WORDS = set("a an the it its of on in into to from at and or with then up down put place pick move "
                 "take get open close turn next target highlighted object objects red blue green yellow white "
                 "black brown gray grey orange pink purple small large long short left right nearest".split())


def _words(text):
    words = re.findall(r"[a-z0-9]+", str(text).lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words} - STOP_WORDS


class PositionMemory:
    schema = "robocasa-position-memory-v1"

    def __init__(self, instruction, records=None):
        self.instruction = str(instruction or "")
        self.records = records
        self.entries = {}
        self.by_thing = {}
        self.catalog = CanonicalTargets()
        self.step = None
        self.revision = 0
        self._save()

    def validate(self, *, label=None, role=None, memory_id=None, thing_id=None):
        if label is not None and (not isinstance(label, str) or not label.strip() or len(label) > 160):
            raise Refused("memory label: a nonempty name, at most 160 characters")
        if role is not None and (not isinstance(role, str) or role not in ROLES):
            raise Refused("memory role: object, destination, fixture or obstacle")
        if memory_id is not None:
            if not isinstance(memory_id, str) or memory_id not in self.entries:
                raise Refused("memory_id: use an existing id from robot.memory (m1, m2, ...)")
            known = self.by_thing.get(thing_id)
            if known is not None and known != memory_id:
                raise Refused(f"Thing#{thing_id} already belongs to {known}; do not merge different instances")

    def resolve(self, target=None, memory_id=None, *, label=None, hint=None):
        try:
            return self.catalog.resolve(label=label, memory_id=memory_id,
                                        linked=self.by_thing.get(getattr(target, "id", None)), hint=hint)
        except ValueError as exc:
            raise Refused(str(exc)) from exc

    def register_targets(self, targets, *, step):
        was_active = self.catalog.active
        try:
            rows = self.catalog.register(targets)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        if was_active:
            return
        self.step = step
        self.entries, self.by_thing = {}, {}
        for row in rows:
            self.entries[row['id']] = dict(id=row['id'], label=row['label'], role=row['role'],
                relevant=True, thing_ids=[], coordinate_kind='object_center', current_xyz=None,
                last_seen_xyz=None, last_seen_step=None, status='not_localized', evidence={},
                warning=None, review=None, last_search=None)
        self._event('catalog', entries=copy.deepcopy(list(self.entries.values())))

    def sync(self, step):
        if step == self.step:
            return
        self.step = step
        changed = []
        for mid, entry in self.entries.items():
            if entry["current_xyz"] is not None and entry["last_seen_step"] != step:
                entry["current_xyz"] = None
                entry["status"] = "last_seen"
                changed.append(mid)
        if changed:
            self._event("freshness", ids=changed)
        else:
            self._save()  # keep the snapshot's current step accurate even if every entry is already stale

    def remember(self, xyz, *, step, label, role=None, memory_id=None, thing_id=None,
                 evidence=None, warning=None, kind="object_center"):
        self.validate(label=label, role=role, memory_id=memory_id, thing_id=thing_id)
        if kind != 'object_center':
            raise Refused('position memory stores object centres only; to_world points are not remembered')
        xyz = [float(v) for v in xyz]
        if len(xyz) != 3 or not all(math.isfinite(v) for v in xyz):
            raise Refused("memory: a measurement must contain three finite coordinates")
        self.sync(step)
        try:
            mid = self.catalog.resolve(label=label, memory_id=memory_id, linked=self.by_thing.get(thing_id))
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        if self.catalog.active and mid is None:
            return None
        if mid is None:
            mid = f"m{len(self.entries) + 1}"
            self.entries[mid] = {"id": mid, "thing_ids": [], "role": None,
                                 "label": label, "last_search": None}
        entry = self.entries[mid]
        if entry.get("coordinate_kind", kind) != kind:
            raise Refused("memory: keep object centres and named surface points in separate entries")
        if thing_id is not None and thing_id > 0:
            self.by_thing[thing_id] = mid
            if thing_id not in entry["thing_ids"]:
                entry["thing_ids"].append(thing_id)
        if role is not None:
            entry["role"] = role
        if self.catalog.active:
            self.catalog.associate_alias(mid, label)
            label = self.catalog.canonical_label(mid)
            role = entry['role']
        # The initial list owns the display name; aliases never rename its row.
        entry.update(label=label, current_xyz=xyz, last_seen_xyz=xyz.copy(), last_seen_step=step,
                     status="measured", coordinate_kind=kind, evidence=evidence or {}, warning=warning,
                     review=None, last_search=None)
        entry["relevant"] = bool(entry["role"] or (_words(label) & _words(self.instruction)))
        self._event("measurement", id=mid, entry=copy.deepcopy(entry))
        return mid

    def miss(self, memory_id, *, step, cameras, reason):
        if memory_id is None:
            return
        self.sync(step)
        entry = self.entries[memory_id]
        entry.update(current_xyz=None, status="not_detected",
                     last_search={"step": step, "cameras": list(cameras), "reason": str(reason)[:240]})
        self._event("search_miss", id=memory_id, search=entry["last_search"])

    def review(self, thing_ids, *, reason):
        changed = []
        for tid in thing_ids:
            mid = self.by_thing.get(tid)
            if mid is None:
                continue
            entry = self.entries[mid]
            if entry.get("review") != reason:
                entry.update(current_xyz=None, status="last_seen", review=reason)
                changed.append(mid)
        if changed:
            self._event("contact_review", ids=changed, reason=reason)

    def snapshot(self):
        return copy.deepcopy({"schema": self.schema, "coordinate_frame": "start", "units": "m",
                              "origin": "floor under initial base; x initially forward, y left, z up; fixed",
                              "step": self.step, "revision": self.revision,
                              "canonical_targets": [{k: row[k] for k in ('id', 'label', 'role')}
                                                    for row in self.catalog.targets],
                              "entries": list(self.entries.values())})

    def feedback(self, *, limit=12, max_chars=4200):
        entries = sorted((e for e in self.entries.values() if e["relevant"]),
                         key=lambda e: e["last_seen_step"] if e["last_seen_step"] is not None else -1,
                         reverse=True)
        if not entries:
            return ""
        lines = ["Position memory (fixed start frame, metres; current=N/A means not remeasured now, "
                 "not proof of absence or motion):"]
        shown = 0
        for entry in entries[:limit]:
            def point(xyz):
                return "N/A" if xyz is None else "(" + ", ".join(f"{v:.3f}" for v in xyz) + ")"
            cameras = ",".join(entry["evidence"].get("cameras", []))
            line = (f"{entry['id']} {entry['label']!r} [{entry['role'] or 'task match'}; "
                    f"{entry['coordinate_kind']}]: last={point(entry['last_seen_xyz'])} "
                    f"at step {entry['last_seen_step']}; "
                    f"current={'last' if entry['current_xyz'] is not None else 'N/A'}"
                    + (f" ({cameras})" if cameras else ""))
            if entry["status"] == "not_detected":
                line += "; not detected in searched views; movement unconfirmed"
            if entry.get("review"):
                line += "; " + entry["review"]
            if entry.get("warning"):
                line += "; warning: " + str(entry["warning"])[:160]
            if len("\n".join(lines)) + len(line) > max_chars - 120:
                break
            lines.append(line)
            shown += 1
        if shown < len(entries):
            lines.append(f"{len(entries) - shown} more task-related entries; robot.memory has all measured entries.")
        return "\n".join(lines)

    def _save(self):
        if self.records is not None:
            self.records.write_json("scene_memory.json", self.snapshot())

    def _event(self, kind, **fields):
        self.revision += 1
        if self.records is not None:
            self.records._append("scene_memory.jsonl", {"kind": kind, "step": self.step,
                                                       "revision": self.revision, **fields})
        self._save()
