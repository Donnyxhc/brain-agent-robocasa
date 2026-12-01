"""Stateful gripper-edge detector and visual evidence recorder for PnP."""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

import numpy as np

logger = logging.getLogger("orchestrator.pnp_release_gate")

PRE_RELEASE = "pre_release"
POST_GRASP = "post_grasp"


class GripperReferee(Protocol):
    def evaluate(
        self,
        *,
        event_type: str,
        task: str,
        scene: str,
        step: int,
        frames: list[dict[str, Any]],
    ) -> dict[str, Any]: ...


@dataclass(frozen=True)
class PnPReleaseGateConfig:
    sample_interval_steps: int = 100
    max_process_samples: int = 4
    closed_confirmation_steps: int = 3
    grasp_confirmation_steps: int = 3
    grasp_max_wait_steps: int = 32
    close_threshold: float = 0.5
    # Zero means unlimited. A positive value limits each event type independently.
    max_triggers: int = 0
    fail_open: bool = True
    output_dir: str = "outputs/pnp_release_gate"

    def __post_init__(self) -> None:
        if self.sample_interval_steps < 1:
            raise ValueError("sample_interval_steps must be >= 1")
        if self.max_process_samples < 0:
            raise ValueError("max_process_samples must be >= 0")
        if self.closed_confirmation_steps < 1:
            raise ValueError("closed_confirmation_steps must be >= 1")
        if self.grasp_confirmation_steps < 1:
            raise ValueError("grasp_confirmation_steps must be >= 1")
        if self.grasp_max_wait_steps < self.grasp_confirmation_steps:
            raise ValueError("grasp_max_wait_steps must be >= grasp_confirmation_steps")
        if self.max_triggers < 0:
            raise ValueError("max_triggers must be >= 0 (zero means unlimited)")


class PnPReleaseGate:
    """Inspect every confirmed post-grasp and pre-release transition.

    The historical class name and metadata key are retained for compatibility.
    Release is evaluated before the open action reaches Sim. Grasp is evaluated
    after the configured number of close actions have reached Sim.
    """

    def __init__(self, config: PnPReleaseGateConfig, referee: GripperReferee) -> None:
        self.config = config
        self.referee = referee
        self._lock = threading.RLock()
        self._episode_id = ""
        self._initial: list[dict[str, Any]] = []
        self._process: deque[list[dict[str, Any]]] = deque(maxlen=config.max_process_samples or 1)
        self._closed_steps = 0
        self._last_is_closed = False
        self._seen_open = False
        self._pending_grasp = False
        self._trigger_counts = {PRE_RELEASE: 0, POST_GRASP: 0}
        self._latest: dict[str, Any] | None = None
        self._history: list[dict[str, Any]] = []
        self._status = "idle"

    def reset(self, *, task: str, scene: str, backend: str, obs: dict[str, Any]) -> None:
        with self._lock:
            self._episode_id = time.strftime("%Y%m%d_%H%M%S") + f"_{time.time_ns() % 1_000_000:06d}_{scene}"
            self._initial = _capture_images(obs, phase="initial", step=0)
            self._process.clear()
            self._closed_steps = 0
            self._last_is_closed = False
            self._seen_open = False
            self._pending_grasp = False
            self._trigger_counts = {PRE_RELEASE: 0, POST_GRASP: 0}
            self._latest = None
            self._history = []
            self._status = "armed"
            self._task = task
            self._scene = scene
            self._backend = backend

    def observe(self, *, step: int, obs: dict[str, Any]) -> None:
        if step <= 0 or step % self.config.sample_interval_steps:
            return
        with self._lock:
            if self.config.max_process_samples:
                self._process.append(_capture_images(obs, phase="progress", step=step))

    def before_step(self, *, action: np.ndarray, backend: str) -> str | None:
        """Update command-edge state and return PRE_RELEASE when due."""
        is_closed = _gripper_value(action, backend) >= self.config.close_threshold
        with self._lock:
            was_closed = self._last_is_closed
            release_due = (
                self._seen_open
                and was_closed
                and self._closed_steps >= self.config.closed_confirmation_steps
                and not is_closed
                and self._allowed(PRE_RELEASE)
            )
            if is_closed:
                if not was_closed and self._seen_open:
                    self._pending_grasp = True
                self._closed_steps = self._closed_steps + 1 if was_closed else 1
            else:
                self._seen_open = True
                self._closed_steps = 0
                self._pending_grasp = False
            self._last_is_closed = is_closed
            if release_due:
                self._start_event(PRE_RELEASE)
                return PRE_RELEASE
            return None

    def after_step(
        self,
        *,
        action: np.ndarray,
        backend: str,
        diagnostics: dict[str, Any] | None = None,
    ) -> str | None:
        """Return POST_GRASP after a close edge has settled in Sim."""
        is_closed = _gripper_value(action, backend) >= self.config.close_threshold
        with self._lock:
            flags = (diagnostics or {}).get("flags", {})
            diagnostics_available = "target_lifted" in flags
            observation_ready = (
                not diagnostics_available
                or bool(flags.get("target_lifted"))
                or self._closed_steps >= self.config.grasp_max_wait_steps
            )
            due = (
                is_closed
                and self._pending_grasp
                and self._closed_steps >= self.config.grasp_confirmation_steps
                and observation_ready
                and self._allowed(POST_GRASP)
            )
            if due:
                self._pending_grasp = False
                self._start_event(POST_GRASP)
                return POST_GRASP
            return None

    def should_trigger(self, *, action: np.ndarray, backend: str) -> bool:
        """Backward-compatible pre-release detector."""
        return self.before_step(action=action, backend=backend) == PRE_RELEASE

    def evaluate(
        self,
        *,
        step: int,
        task: str,
        scene: str,
        obs: dict[str, Any],
        action: np.ndarray,
        ground_truth: dict[str, Any] | None = None,
        on_started: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Backward-compatible pre-release evaluation entrypoint."""
        return self.evaluate_event(
            event_type=PRE_RELEASE,
            step=step,
            task=task,
            scene=scene,
            obs=obs,
            action=action,
            ground_truth=ground_truth,
            on_started=on_started,
        )

    def evaluate_event(
        self,
        *,
        event_type: str,
        step: int,
        task: str,
        scene: str,
        obs: dict[str, Any],
        action: np.ndarray,
        ground_truth: dict[str, Any] | None = None,
        on_started: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        if event_type not in {PRE_RELEASE, POST_GRASP}:
            raise ValueError(f"unsupported gripper referee event: {event_type}")
        current = _capture_images(obs, phase=event_type, step=step)
        with self._lock:
            frames = [*self._initial]
            for sample in self._process:
                frames.extend(sample)
            frames.extend(current)
            event_index = self._trigger_counts[event_type]
            event_id = f"{event_type}_{event_index:02d}_step_{step:05d}"
            started = {
                "event": "pnp_gripper_referee",
                "event_type": event_type,
                "phase": "evaluating",
                "event_id": event_id,
                "event_index": event_index,
                "step": step,
                "gripper_value": _gripper_value(action, self._backend),
                "evidence_frames": len(frames),
                "images": _image_snapshot(frames),
            }
            self._latest = started
        if on_started:
            on_started(self.snapshot(include_images=True))

        started_at = time.time()
        try:
            response = self.referee.evaluate(
                event_type=event_type,
                task=task,
                scene=scene,
                step=step,
                frames=frames,
            )
            result = {
                **started,
                "phase": "complete",
                "ok": True,
                "latency_s": round(time.time() - started_at, 3),
                **response,
            }
        except Exception as exc:  # noqa: BLE001
            logger.exception("PnP %s referee failed", event_type)
            result = {
                **started,
                "phase": "error",
                "ok": False,
                "latency_s": round(time.time() - started_at, 3),
                "error": f"{type(exc).__name__}: {exc}",
                "result": _error_result(event_type, fail_open=self.config.fail_open),
                **getattr(exc, "vlm_metadata", {}),
            }
        if ground_truth:
            result["ground_truth"] = ground_truth
        artifact_dir = self._write_artifacts(event_id, task, scene, frames, result)
        result["artifact_dir"] = str(artifact_dir)
        result["images"] = _image_snapshot(frames)
        with self._lock:
            self._latest = result
            self._history.append(result)
            self._status = "armed"
        return result

    def snapshot(self, *, include_images: bool = False) -> dict[str, Any]:
        with self._lock:
            latest = dict(self._latest or {})
            history = [dict(event) for event in self._history]
            if not include_images:
                latest.pop("images", None)
                for event in history:
                    event.pop("images", None)
            return {
                "enabled": True,
                "status": self._status,
                "episode_id": self._episode_id,
                "config": asdict(self.config),
                "sampled_steps": [sample[0]["step"] for sample in self._process if sample],
                "trigger_count": sum(self._trigger_counts.values()),
                "trigger_counts": dict(self._trigger_counts),
                "latest": latest or None,
                "history_count": len(self._history),
                "history": history,
            }

    def _allowed(self, event_type: str) -> bool:
        return self.config.max_triggers == 0 or self._trigger_counts[event_type] < self.config.max_triggers

    def _start_event(self, event_type: str) -> None:
        self._trigger_counts[event_type] += 1
        self._status = "evaluating"

    def _write_artifacts(
        self,
        event_id: str,
        task: str,
        scene: str,
        frames: list[dict[str, Any]],
        result: dict[str, Any],
    ) -> Path:
        output = Path(self.config.output_dir).expanduser().resolve() / self._episode_id / event_id
        image_dir = output / "images"
        image_dir.mkdir(parents=True, exist_ok=True)
        manifest = []
        for index, frame in enumerate(frames):
            filename = f"{index:03d}_{frame['phase']}_step{frame['step']:05d}_{_safe(frame['camera'])}.jpg"
            (image_dir / filename).write_bytes(frame["jpeg"])
            manifest.append({key: frame[key] for key in ("phase", "step", "camera")} | {"file": f"images/{filename}"})
        serializable = _without_binary(result)
        (output / "event.json").write_text(
            json.dumps({"task": task, "scene": scene, "frames": manifest, **serializable}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return output


def _error_result(event_type: str, *, fail_open: bool) -> dict[str, Any]:
    if event_type == POST_GRASP:
        return {
            "verdict": "uncertain",
            "object_grasped": False,
            "target_object_grasped": False,
            "object_lifted": False,
            "confidence": 0.0,
            "grasp_relation": "unknown",
            "reason": "referee request failed",
            "evidence": [],
        }
    return {
        "verdict": "uncertain",
        "safe_to_release": fail_open,
        "predicted_task_success": False,
        "confidence": 0.0,
        "target_relation": "unknown",
        "reason": "referee request failed",
        "evidence": [],
    }


def _capture_images(obs: dict[str, Any], *, phase: str, step: int) -> list[dict[str, Any]]:
    return [
        {"phase": phase, "step": int(step), "camera": name, "jpeg": _encode_jpeg(np.asarray(image)[0])}
        for name, image in sorted(obs.get("images", {}).items())
    ]


def _encode_jpeg(image: np.ndarray, quality: int = 85) -> bytes:
    from io import BytesIO
    from PIL import Image

    frame = np.asarray(image)
    if frame.dtype != np.uint8:
        frame = np.clip(frame * (255.0 if float(frame.max(initial=0)) <= 1.5 else 1.0), 0, 255).astype(np.uint8)
    buffer = BytesIO()
    Image.fromarray(frame).save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def _gripper_value(action: np.ndarray, backend: str) -> float:
    array = np.asarray(action)
    if array.ndim == 2:
        array = array[0]
    index = 11 if backend == "robocasa" else 6
    if array.shape != (12,) or backend not in {"robocasa", "groot_robocasa", "rldx_robocasa365"}:
        raise ValueError(f"unsupported PnP gate action contract backend={backend!r} shape={array.shape}")
    return float(array[index])


def _image_snapshot(frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "phase": frame["phase"],
            "step": frame["step"],
            "camera": frame["camera"],
            "jpeg_b64": base64.b64encode(frame["jpeg"]).decode("ascii"),
        }
        for frame in frames
    ]


def _without_binary(value: Any) -> Any:
    if isinstance(value, bytes):
        return "<binary>"
    if isinstance(value, dict):
        return {str(key): _without_binary(item) for key, item in value.items() if key != "images"}
    if isinstance(value, list):
        return [_without_binary(item) for item in value]
    return value


def _safe(value: str) -> str:
    return "".join(char if char.isalnum() or char in "-_" else "_" for char in value)
