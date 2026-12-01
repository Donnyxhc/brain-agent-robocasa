"""The RoboCasa simulator server: ``python -m hexashell.benches.robocasa.server <fd>``.

Started by the episode side (:class:`hexashell.benches.session.BenchSession`) with one end of a
socket pair as file descriptor ``fd`` (or kept warm by :mod:`hexashell.benches.daemon`), in the RoboCasa Python environment.  It answers the requests
of :class:`hexashell.benches.armserver.ArmServer` (open, observe, state, reach, goto, arc,
push_arc, home, gripper, wait, close) and ``drive``.  The log rows of a motion end with the base's x, y and
heading.  Poses are 4x4 in the start frame (see :mod:`.sim`); the hand's are of the tool axes.
"""

from __future__ import annotations

import sys
import time

import numpy as np

from ..armserver import ArmServer, Refused, main as serve_main, prepare  # noqa: F401 - for the warm server
from . import control, sim as S


class Server(ArmServer):
    floor_z = control.FLOOR_Z
    reach_where = "with the base where it is"

    def __init__(self):
        super().__init__()
        self.sim: S.CasaSim | None = None
        self.robot: control.Robot | None = None
        self.start_tcp_base: np.ndarray | None = None
        self.vla = None

    def open(self, task: str, seed: int, size: int = 512, split: str = "pretrain50",
             record_dir: str | None = None) -> dict:
        self.close_vla()
        t0 = time.time()
        if self.sim is None or self.sim.task != task or self.sim.size != int(size) or self.sim.split != split:
            if self.sim is not None:
                self.sim.close()
            self.sim = S.CasaSim(task, size=int(size), split=split)
        facts = self.sim.reset(int(seed))
        self.robot = control.Robot(self.sim)
        tcp = self.sim.tcp()
        bx, by, byaw = self.sim.base()
        self.start_tcp_base = np.linalg.inv(S.planar_pose(bx, by, byaw)) @ tcp
        self.home_joints = self.sim.arm_joints()
        if record_dir:
            self.sim.start_recording(record_dir)
        return {"facts": facts, "start": self.sim.proprio(), "seconds": round(time.time() - t0, 2),
                "base_controller": self.robot.base.kind, "level": self.robot.level()}

    def close_vla(self):
        runner, self.vla = self.vla, None
        if runner is not None:
            try:
                runner.close()
            except Exception as exc:
                print(f"XR1 cleanup: {exc}", file=sys.stderr, flush=True)

    def op_run_vla(self, **kwargs):
        from .vla import VLARunner, validate
        monitor_config = kwargs.pop("_monitor_config", {})
        monitor_dir = kwargs.pop("_monitor_dir", None)
        try:
            validate(kwargs.get("operation"), kwargs.get("target"), kwargs.get("max_steps", 320),
                     kwargs.get("base_clip", .1), kwargs.get("force_reset", False), kwargs.get("instruction"))
        except ValueError as exc:
            raise Refused(str(exc)) from None
        if self.vla is None:
            self.vla = VLARunner(self.sim, self.robot, monitor_config=monitor_config,
                                 monitor_dir=monitor_dir)
        result = self.vla.run(**kwargs)
        result['grip_level'] = self.robot.level()
        return self._reply(result)

    def op_finish_recording(self) -> dict:
        return {"recording": self.sim.stop_recording() if self.sim is not None else None}

    def op_close(self) -> dict:
        self.close_vla()
        try:
            return self.op_finish_recording()
        finally:
            super().op_close()

    def home_goal(self) -> np.ndarray:
        """The start pose relative to the base, where the base is now."""
        bx, by, byaw = self.sim.base()
        return S.planar_pose(bx, by, byaw) @ self.start_tcp_base

    def op_drive(self, target, about=None) -> dict:
        target = np.asarray(target, float).reshape(-1)
        if target.size != 3 or not np.all(np.isfinite(target)):
            raise Refused("drive: the target is (x, y, heading in radians)")
        if about is not None:
            about = np.asarray(about, float).reshape(-1)
            if about.size != 2 or not np.all(np.isfinite(about)):
                raise Refused("drive: about is a floor point (x, y)")
        return self._reply(self.robot.drive(target, about))


if __name__ == "__main__":
    server = Server()
    try:
        serve_main(sys.argv[1:], server)
    finally:
        server.op_close()
