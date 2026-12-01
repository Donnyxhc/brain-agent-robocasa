"""Optional observer: one video frame and one trajectory sample per control step.

No stepping, control, or success logic lives here. Videos follow simulation time,
not the wall time spent planning. Frame index equals the environment step.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np

from . import protocol as P


class VideoWriter:
    def __init__(self, path: Path, size: int):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("--record-video requires ffmpeg on PATH")
        self.log = path.with_suffix(".ffmpeg.log").open("wb")
        try:
            self.proc = subprocess.Popen(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
                 "-pixel_format", "rgb24", "-video_size", f"{size}x{size}",
                 "-framerate", str(1 / P.STEP_S), "-i", "pipe:0", "-an",
                 "-c:v", "libx264", "-threads", "1", "-preset", "veryfast", "-crf", "23",
                 "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.log)
        except BaseException:
            self.log.close()
            raise

    def write(self, rgb: np.ndarray) -> None:
        self.proc.stdin.write(np.ascontiguousarray(rgb, dtype=np.uint8).tobytes())

    def close(self) -> None:
        error = None
        try:
            self.proc.stdin.close()
        except OSError as exc:
            error = exc
        try:
            code = self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            raise RuntimeError("ffmpeg did not finalize within 15 seconds")
        finally:
            self.log.close()
        if error or code:
            raise RuntimeError(f"ffmpeg failed ({code}): {error}; inspect videos/*.ffmpeg.log")


class EpisodeRecording:
    def __init__(self, sim, directory: str, *, writer_factory=VideoWriter):
        self.sim = sim
        self.root = Path(directory)
        (self.root / "videos").mkdir(parents=True, exist_ok=True)
        self.writers = {}
        self.rows = []
        self.frames = {cam: 0 for cam in P.CAMERAS}
        self.errors = []
        self.closed = False
        self.meta = {
            "status": "recording", "fps": 1 / P.STEP_S, "step_s": P.STEP_S,
            "frame_to_step": "frame_index = environment_step (includes initial frame 0)",
            "time_axis": "simulation time; model thinking pauses are omitted",
            "coordinate_frame": "initial robot base; x forward, y left, z up; metres and radians",
            "facts": sim.facts, "to_start": np.asarray(sim.to_start).tolist(),
            "qpos_joints": [{"name": sim.model.joint(i).name,
                             "qpos_address": int(sim.model.jnt_qposadr[i])}
                            for i in range(sim.model.njnt)],
            "videos": {cam: f"videos/{cam}.mp4" for cam in P.CAMERAS},
        }
        self._metadata()
        try:
            for cam in P.CAMERAS:
                self.writers[cam] = writer_factory(self.root / self.meta["videos"][cam], sim.size)
        except Exception as exc:
            self.errors.append(str(exc))
            self.close()
            raise

    def _metadata(self):
        self.meta.update(frames=self.frames.copy(), samples=len(self.rows), errors=self.errors.copy())
        tmp = self.root / "recording.json.tmp"
        tmp.write_text(json.dumps(self.meta, ensure_ascii=False, indent=2))
        tmp.replace(self.root / "recording.json")

    def capture(self) -> None:
        sim = self.sim
        try:
            if sim.steps != len(self.rows):
                raise RuntimeError(f"nonconsecutive recording step: {sim.steps} after {len(self.rows)} samples")
            self.rows.append({"step": sim.steps, "tcp": sim.tcp().copy(), "base": sim.base().copy(),
                              "width": sim.finger_width(), "qpos": sim.data.qpos.copy(),
                              "qvel": sim.data.qvel.copy(), "success": sim.success})
            for cam, writer in self.writers.items():
                writer.write(sim.picture(cam)[::-1])  # OpenGL bottom-up -> RGB top-down
                self.frames[cam] += 1
        except Exception as exc:
            self.errors.append(f"step {sim.steps}: {type(exc).__name__}: {exc}")
            self._metadata()
            raise

    def close(self) -> dict:
        if self.closed:
            return self.meta
        self.closed = True
        for cam, writer in self.writers.items():
            try:
                writer.close()
            except Exception as exc:
                self.errors.append(f"{cam}: {exc}")
        try:
            if self.rows:
                arrays = {k: np.asarray([row[k] for row in self.rows]) for k in self.rows[0]}
                arrays["time_s"] = arrays["step"] * P.STEP_S
                arrays["to_start"] = self.sim.to_start
                np.savez_compressed(self.root / "trajectory.npz", **arrays)
                write_plots(self.root, arrays)
        except Exception as exc:
            self.errors.append(f"trajectory: {exc}")
        self.meta["status"] = "error" if self.errors else "complete"
        self._metadata()
        return self.meta


def write_plots(root: Path, arrays: dict) -> None:
    """Standalone SVG plots without adding a plotting dependency to the simulator."""
    plots = root / "plots"
    plots.mkdir(exist_ok=True)
    tcp, base, ts = arrays["tcp"][:, :3, 3], arrays["base"], arrays["time_s"]
    panels = [
        ("TCP XY (m)", [(tcp[:, 0], tcp[:, 1], "TCP")]),
        ("TCP XZ (m)", [(tcp[:, 0], tcp[:, 2], "TCP")]),
        ("TCP position / simulation time (s, m)", [(ts, tcp[:, i], name) for i, name in enumerate("xyz")]),
        ("Base XY (m)", [(base[:, 0], base[:, 1], "base")]),
        ("Base heading / simulation time (s, rad)", [(ts, base[:, 2], "heading")]),
        ("Finger width / simulation time (s, m)", [(ts, arrays["width"], "width")]),
    ]
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="900" viewBox="0 0 1100 900">',
             '<rect width="1100" height="900" fill="white"/>']
    for i, (title, series) in enumerate(panels):
        ox, oy = (i % 2) * 550, (i // 2) * 300
        xs, ys = np.concatenate([s[0] for s in series]), np.concatenate([s[1] for s in series])
        xmin, xmax, ymin, ymax = float(xs.min()), float(xs.max()), float(ys.min()), float(ys.max())
        dx, dy = max(xmax - xmin, 1e-6), max(ymax - ymin, 1e-6)
        parts += [f'<g transform="translate({ox},{oy})" font-family="sans-serif" font-size="12">',
                  f'<text x="50" y="24">{title}</text>',
                  '<path d="M50 45 V255 H520" fill="none" stroke="#777"/>',
                  f'<text x="50" y="278">x: {xmin:.4g} to {xmax:.4g}; y: {ymin:.4g} to {ymax:.4g}</text>']
        for j, (x, y, label) in enumerate(series):
            color = ("#0072b2", "#d55e00", "#009e73")[j % 3]
            points = " ".join(f"{50 + (a-xmin)/dx*470:.2f},{255-(b-ymin)/dy*210:.2f}" for a, b in zip(x, y))
            parts += [f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="1.5"/>',
                      f'<text x="{330+j*60}" y="40" fill="{color}">{label}</text>']
        parts.append('</g>')
    parts.append('</svg>')
    (plots / "trajectory.svg").write_text("\n".join(parts))
