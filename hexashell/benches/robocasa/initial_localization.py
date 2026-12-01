"""One enforced, visual-only inventory before the first agent motion.

The planner enumerates instruction referents from the initial pictures. This
guard enforces attempted localization, not semantic completeness or identity.
"""
from __future__ import annotations

import copy
import math

from ...errors import Refused
from ...kernel.host import CallFailed
from ...robot import results as RR
from .memory import ROLES


MOTIONS = {"run_vla", "goto", "arc", "push_arc", "rim_pick", "drive", "home", "gripper", "wait"}


class InitialLocalization:
    def __init__(self, host):
        self.host = host
        self.required = False
        self.report = {"schema": "robocasa-initial-localization-v1", "status": "pending",
                       "instruction": host.facts.get("instruction", ""), "step": 0,
                       "coordinate_frame": "start", "units": "m", "targets": []}

    def require(self):
        self.required = True
        self._save()

    def guard(self, name, kwargs):
        if (self.required and self.report["status"] != "complete" and name in MOTIONS
                and not (name in {"goto", "arc", "push_arc", "rim_pick", "drive"}
                         and kwargs.get("dry_run") is True)):
            raise CallFailed("RobotError", "Initial localization required: before any motion, inspect the "
                             "initial left/right/wrist pictures and call robot.localize_initial([...]) for "
                             "ALL instruction objects, source/destination surfaces and operated fixtures. "
                             "Visible entries need cam and xy; unseen entries need a reason. No motion ran.")

    def _save(self):
        records = getattr(self.host.session, "rec", None)
        if records is not None:
            records.write_json("initial_localization.json", self.report)

    def _validate(self, targets):
        if not isinstance(targets, (list, tuple)) or not 1 <= len(targets) <= 32:
            raise Refused("localize_initial: provide 1-32 instruction referents, not an empty checklist")
        out, labels = [], set()
        for item in targets:
            if not isinstance(item, dict):
                raise Refused("localize_initial: each entry is a dict with label, role and visible")
            label, role, visible = item.get("label"), item.get("role"), item.get("visible")
            self.host.memory.validate(label=label, role=role)
            if label is None or role not in ROLES or type(visible) is not bool:
                raise Refused("localize_initial: label, role and visible=True/False are required")
            if label.strip().casefold() in labels:
                raise Refused("localize_initial: give distinct instances distinct labels")
            labels.add(label.strip().casefold())
            query = item.get("query", label)
            if not isinstance(query, str) or not query.strip() or len(query) > 160:
                raise Refused("localize_initial: query is a short visual noun phrase")
            entry = dict(label=label.strip(), role=role, visible=visible, query=query.strip(),
                         aliases=item.get('aliases', []))
            if visible:
                cam = self.host.check_cam(item.get("cam"))
                xy = item.get("xy")
                if (not isinstance(xy, (list, tuple)) or len(xy) != 2
                        or any(isinstance(v, bool) or not isinstance(v, (int, float))
                               or not math.isfinite(v) for v in xy)):
                    raise Refused("localize_initial: visible entries need cam and finite pixel xy=[x,y]")
                image = self.host.session.first.get(cam)
                if image is None or not (0 <= xy[0] < image.shape[1] and 0 <= xy[1] < image.shape[0]):
                    raise Refused("localize_initial: pixel must lie inside that initial camera picture")
                entry.update(cam=cam, xy=list(xy))
            else:
                reason = item.get("reason")
                if not isinstance(reason, str) or not reason.strip() or len(reason) > 320:
                    raise Refused("localize_initial: unseen entries need a short reason, not invented pixels")
                entry["reason"] = reason.strip()
            out.append(entry)
        return out

    def run(self, targets):
        if self.report["status"] == "complete":
            raise Refused("localize_initial already completed; use normal measure/to_world afterwards")
        if self.host.session.step != 0:
            raise Refused("localize_initial only uses the unmoved initial scene (step 0)")
        entries = self._validate(targets)  # reject malformed lists before any perception call
        self.host.memory.register_targets(entries, step=0)
        self.report.update(status="running", targets=[])
        self._save()
        for item in entries:
            row = {**item, "status": "not_localized", "xyz": None, "memory_id": self.host.memory.catalog.lookup(item['label']), "attempts": []}
            self.report["targets"].append(row)
            # A planner-selected pixel anchors the visible instance. Text is a
            # fallback, and the only search available for an unseen referent.
            queries = ([("pixel", (item["cam"], item["xy"]))] if item["visible"] else [])
            queries.append(("text", item["query"]))
            for mode, target in queries:
                attempt = {"mode": mode, "found": False}
                row["attempts"].append(attempt)
                try:
                    thing = self.host._measure(target, label=item["label"], role=item["role"],
                                               memory_id=row['memory_id'])
                except (Refused, RR.NotFound, RuntimeError) as exc:
                    attempt["reason"] = str(exc)[:400]
                else:
                    attempt["found"] = bool(thing.found and thing.center_xyz is not None)
                    if attempt["found"]:
                        mid = self.host.memory.resolve(thing)
                        row.update(status="localized", xyz=list(thing.center_xyz), memory_id=mid,
                                   coordinate_kind="object_center", cameras=list(thing.views),
                                   warning=thing.warning,
                                   identity="planner candidate; visual identity is not independently verified")
                        break
                    attempt["reason"] = thing.why_missing or "no valid 3-D measurement"
            self._save()  # preserve completed attempts if the process is interrupted
        self.report["status"] = "complete"
        self._save()
        self.host.log({"kind": "initial_localization", "step": 0,
                       "targets": len(entries), "localized": sum(r["xyz"] is not None
                                                                 for r in self.report["targets"])})
        return copy.deepcopy(self.report)
