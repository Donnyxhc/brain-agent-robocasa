"""A RoboCasa episode: the simulator server, the robot calls, the task card and the verdict.

The server (:mod:`.server`) runs in the RoboCasa Python environment; :class:`CasaSession` starts it,
opens the episode (task, seed -> a kitchen of the split) and answers the cells' robot calls
through :class:`.host.CasaHost`.  Records: ``server.log`` (the server's output) next to the usual
files; ``states.jsonl`` has one line per control step.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from ..pose import shown_angles
from ..session import ArmSession
from . import protocol as P
from .host import FINGER_STROKE_M, CasaHost

ROOT = Path(__file__).resolve().parents[3]
SKILLS = ROOT / "skills" / "robocasa"
CAMERA_WORDS = {"left": "high up behind the base on its left, looking ahead and down",
                "right": "high up behind the base on its right, looking ahead and down",
                "wrist": "on the hand, looking where the fingers point"}


def skill(task: str) -> str | None:
    path = SKILLS / f"{task}.md"
    return path.read_text(encoding="utf-8").strip() if path.exists() else None


class CasaSession(ArmSession):
    bench = "robocasa"
    replaceable_cell_feedback = True
    proxy = "hexashell.benches.robocasa.proxy"
    server_module = "hexashell.benches.robocasa.server"
    host_class = CasaHost

    def __init__(self, info: dict[str, Any], *, python: str, env_file: str | None = None,
                 egl_device: str | None = None, size: int = P.IMAGE_SIZE):
        super().__init__(info, python=python, env_file=env_file, egl_device=egl_device, size=size)
        self.task = str(info["task_name"])
        self.seed = int(info["eval_seed"])
        self.split = P.split_of(info.get("split"))
        self.record_video = False
        self.recording = None
        self.trace_cell = 0
        self.trace = None
        P.task_set(self.task)

    def open_args(self) -> dict[str, Any]:
        args = {"task": self.task, "seed": self.seed, "split": self.split}
        if self.record_video:
            args["record_dir"] = str(self.rec.dir.resolve())
            from ...runtime.tooltrace import ToolTrace

            self.trace = ToolTrace(self.rec)
        return args

    def dispatch(self, name: str, args: tuple, kwargs: dict) -> Any:
        if self.trace is not None:
            return self.trace.invoke(self, name, args, kwargs)
        return super().dispatch(name, args, kwargs)

    def cell_feedback(self) -> str:
        if self.host is None:
            return ""
        self.host.memory.sync(self.step)
        memory = self.host.memory.feedback()
        if (self.host.initial_localization.required
                and self.host.initial_localization.report["status"] != "complete"):
            return "INITIAL LOCALIZATION PENDING: call robot.localize_initial([...]) before any motion.\n" + memory
        report = self.host.initial_localization.report
        if report["status"] == "complete" and self.step == 0:
            missing = [entry["label"] for entry in report["targets"] if entry["xyz"] is None]
            summary = (f"Initial localization attempted at step 0: "
                       f"{len(report['targets']) - len(missing)}/{len(report['targets'])} localized. "
                       + ("Unresolved (N/A): " + ", ".join(missing) + "." if missing else ""))
            return summary + "\n" + memory
        return memory

    def close(self) -> None:
        try:
            if self.record_video and self.server is not None:
                self.recording = self.call("finish_recording").get("recording")
                if not self.recording or self.recording.get("status") != "complete":
                    self.errors.append("recording did not complete; inspect recording.json and server.log")
        except Exception as exc:
            self.errors.append(f"recording finalization: {exc}")
        finally:
            super().close()

    # -- names -----------------------------------------------------------------------------------
    def record_name(self) -> str | None:
        return f"{self.task}_s{self.seed}"

    def labels(self) -> dict[str, Any]:
        return {"task": self.task, "seed": self.seed, "layout": self.facts.get("layout_id")}

    def card(self, settings) -> tuple[str, dict]:
        self._monitor_settings = settings  # host-only; keys never enter the task card
        self.host.initial_localization.require()
        f, host = self.facts, self.host
        horizon = int(f.get("horizon") or P.HORIZON[self.task])
        tcp = host.start_tcp
        p, y, r = (round(v) + 0 for v in shown_angles(tcp[:3, :3]))  # + 0: no "-0"
        xyz = ", ".join(f"{v:.3f}" for v in tcp[:3, 3])
        opening = max(0.0, min(1.0, float(host.proprio["width"]) / FINGER_STROKE_M))
        lines = ["# Task card", "",
                 f"Instruction (from the benchmark; it is authoritative): {f.get('instruction')!r}",
                 f"Task: {self.task} (RoboCasa)",
                 f"Step budget: {horizon} steps ({horizon * P.STEP_S:.0f} s of simulated time) for the whole episode "
                 f"(used so far: {self.step or 0}). The episode ends by itself the moment the task is done.",
                 f"Start pose of the hand (robot.home() returns to it): grasp point ({xyz}), pitch {p} yaw {y} "
                 f"roll {r}, gripper opening {opening:.2f}.",
                 "The base starts at (0, 0) heading 0: the start frame has its origin on the floor under the base, "
                 "x forward, y to the left, z up."]
        shown = [c for c in self.cams if c in self.first]
        words = "; ".join(f"{c} ({CAMERA_WORDS[c]})" for c in shown)
        lines.append(f"Pictures 1-{len(shown)} below: {words}, at the start; they stay in the conversation.")
        lines += ["", "MANDATORY FIRST PHASE: inspect these initial pictures and enumerate ALL instruction "
                  "objects, source/destination surfaces and operated fixtures. Before any motion, call "
                  "robot.localize_initial(targets) with that complete checklist. Visible targets require "
                  "cam and xy pixels; unseen targets require visible=False and a reason. Localization "
                  "attempts use no simulation steps. Unresolved targets are recorded as N/A and do not "
                  "block subsequent work once the checklist has been attempted. Then use normal perception "
                  "and position memory; no repeated mandatory scans."]
        used = {"task": self.task, "skill": False}
        if settings.skills:
            text = skill(self.task)
            if text:
                lines += ["", "ACTION PRIORITY OVERRIDE: follow each skill's feat first-attempt flow; only its explicitly marked native recipes and historical evidence are fallbacks. For skills with no VLA stage (navigation, straight drawer/rack motion, buttons), retain the native method. "
                          "For each pick/place/arc/push_arc/rim_pick operation, prefer robot.run_vla with the matching "
                          "operation first and ONE short English verb + explicit object instruction, e.g. "
                          "robot.run_vla('open the cabinet', operation='arc'). Only that subtask text is sent "
                          "to Xiaomi; never send the full task or chain actions. Inspect fresh views. "
                          "Use a native pick/place/arc/push_arc/rim_pick fallback recipe only after an "
                          "unproductive or failed VLA attempt and verified posture/contact/geometry. "
                          "Before pick/place align the wrist view and gripper with the graspable part; "
                          "rim grasps aim at a visible rim, one finger inside and one outside. "
                          "Monitor runs only for movable-object pick/rim_pick and place, not arc/push_arc fixtures. "
                          "grasp_review follows settled closure AND VLA extraction with RGB target co-motion/clearance; "
                          "inspect, then goto/drive carries. A capture candidate or cap is not verified grasp. "
                          "Approved place release completes logged bounded stationary opening; release_review still "
                          "requires GPT to check release/support. GPT checks possible transport loss. "
                          "No oracle empty-hand guard or continuous loss monitor. Use goto for "
                          "transport; at a verified aligned pre-placement pose use operation='place' for "
                          "final approach/release. Keep the rim hold during placement; align the held "
                          "object with the support/opening, not fingers onto the destination rim. "
                          "The native manual pick/place recipes are fallbacks, not the first attempt. "
                          "goto, drive and gripper still prepare, carry and recover.", "", "## Notes for this task", "", text]
                used["skill"] = True
        return "\n".join(lines) + "\n", used

    def result_fields(self, verdict: dict) -> dict[str, Any]:
        f = self.facts
        seed_set = P.seed_set(self.seed) if self.split == "pretrain50" else None
        return {"task": self.task, "seed": self.seed, "split": self.split, "task_set": P.task_set(self.task),
                "seed_set": seed_set, "layout_id": f.get("layout_id"), "style_id": f.get("style_id"),
                "instruction": self.instruction,
                **({"recording": self.recording} if self.record_video else {})}

    # -- records ---------------------------------------------------------------------------------
    def row_extra(self, rest: np.ndarray) -> dict[str, Any]:
        return {"base": [round(float(rest[0]), 5), round(float(rest[1]), 5), round(math.degrees(float(rest[2])), 3)]}
