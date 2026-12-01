"""Lossless records of public robot calls, independent of cell print statements."""
from __future__ import annotations

import dataclasses
import time

import numpy as np


class ToolTrace:
    def __init__(self, rec):
        self.rec = rec
        self.number = 0
        self.artifact = 0
        self.observations = set()

    def pack(self, value):
        if isinstance(value, np.ndarray):
            self.artifact += 1
            path = f"call_artifacts/{self.artifact:06d}.npy"
            target = self.rec.dir / path
            target.parent.mkdir(exist_ok=True)
            np.save(target, value, allow_pickle=False)
            return {"array": path, "shape": list(value.shape), "dtype": str(value.dtype)}
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return {"type": type(value).__name__,
                    "fields": {f.name: self.pack(getattr(value, f.name)) for f in dataclasses.fields(value)}}
        if isinstance(value, dict):
            return {str(k): self.pack(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.pack(v) for v in value]
        if isinstance(value, np.generic):
            return value.item()
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        return {"type": type(value).__name__, "repr": repr(value)}

    def invoke(self, session, name, args, kwargs):
        self.number += 1
        start = time.time()
        row = {"call_id": self.number, "cell_id": session.trace_cell, "name": name,
               "start_unix_s": start, "step_before": session.step,
               "args": self.pack(args), "kwargs": self.pack(kwargs)}
        # Flush the inputs first so interrupted calls still have a record.
        self.rec._append("call_inputs.jsonl", row)
        try:
            result = session.host.dispatch(name, args, kwargs)
        except BaseException as exc:
            row["status"] = "exception"
            row["exception"] = {"type": type(exc).__name__, "message": str(exc),
                                "kind": getattr(exc, "kind", None), "text": getattr(exc, "text", None)}
            raise
        else:
            row["status"] = "returned"
            row["output"] = self.pack(result)
            return result
        finally:
            row.update(step_after=session.step, seconds=time.time()-start, end_unix_s=time.time())
            row["video_frame_range"] = [row["step_before"], row["step_after"]]
            self.rec._append("calls.jsonl", row)
            cached = getattr(session.host, "_views", None)
            if cached is not None:
                step, views = cached
                for cam, view in views.items():
                    key = (step, cam)
                    if key not in self.observations:
                        self.observations.add(key)
                        self.rec._append("observations.jsonl", {"step": step, "cam": cam,
                                                               "data": self.pack(view)})
