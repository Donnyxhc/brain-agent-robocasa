"""Only exhausted requests and caught controller failures invalidate an episode."""
import json
import time
from types import SimpleNamespace

import pytest

from hexashell.runtime.episode import Episode, Settings
from hexashell.runtime.llm import Gateway
from hexashell.runtime.records import Records
from hexashell.runtime.service_errors import record_failure, request_failure, vla_failures


def test_planner_retry_success_is_not_an_episode_error(tmp_path, monkeypatch):
    rec = Records(tmp_path, {}, name="planner")
    episode = Episode.__new__(Episode)
    episode.rec, episode.errors = rec, []
    gateway = Gateway("https://unused.invalid/v1", "fake-key", "fake-model", log=episode._gateway_event)
    replies = iter([(503, None, "overloaded"), (200, {"choices": [{"message": {"content": "OK"}}]}, None)])
    monkeypatch.setattr(gateway, "_post", lambda *args: next(replies))
    monkeypatch.setattr(gateway, "_sleep", lambda *args: None)
    try:
        reply = gateway.ask([], [], deadline=time.monotonic() + 100)
        assert reply.text == "OK" and reply.attempts == 2
        assert episode.errors == [] and episode._pending_request_failure is None
        assert not (rec.dir / "service_errors.jsonl").exists()
        assert len((rec.dir / "events.jsonl").read_text().splitlines()) == 2
    finally:
        gateway.close()
        rec.close()


def test_planner_exhausted_retries_mark_episode(tmp_path, monkeypatch):
    rec = Records(tmp_path, {}, name="planner")
    episode = Episode.__new__(Episode)
    episode.rec, episode.errors = rec, []
    episode.s = Settings(budget_s=100)
    episode.session = SimpleNamespace(over=False)
    episode.turns, episode.tools = 0, []
    episode.t_agent = time.monotonic()
    episode.deadline = episode.t_agent + 100
    episode.conv = SimpleNamespace(trim=lambda: [], wire=lambda: [])
    gateway = Gateway("https://unused.invalid/v1", "fake-key", "fake-model", retries=1,
                      log=episode._gateway_event)
    episode.gateway = gateway
    monkeypatch.setattr(gateway, "_post", lambda *args: (503, None, "overloaded"))
    monkeypatch.setattr(gateway, "_sleep", lambda *args: None)
    try:
        episode._loop()
        assert episode.end == "gateway_error" and len(episode.errors) == 1
        failure = json.loads((rec.dir / "service_errors.jsonl").read_text())
        assert failure["status"] == 503 and failure["attempt"] == 2
    finally:
        gateway.close()
        rec.close()


@pytest.mark.parametrize("event", [
    {"kind": "request", "status": 401, "error": "unauthorized"},
    {"kind": "request", "status": 0, "error": "ReadTimeout"},
    {"kind": "request", "status": 200, "error": "answer without choices"},
    {"kind": "request", "status": 500, "error": ""},
])
def test_failed_request_detection(event):
    assert request_failure(event)["service"] == "planner"


def test_monitor_uncertainty_and_normal_caps_are_not_service_failures():
    review = {"ok": True, "result": {"verdict": "uncertain"},
              "attempts": [{"kind": "request", "status": 503, "error": "temporary"},
                           {"kind": "request", "status": 200}]}
    assert list(vla_failures({"stop": "monitor_review", "monitor": review})) == []
    assert list(vla_failures({"stop": "cap"})) == []
    assert request_failure({"kind": "request", "status": 200}) is None


def test_vla_and_earlier_monitor_failures_are_preserved(tmp_path):
    broken = {"ok": False, "checkpoint": "closed", "error": "invalid JSON",
              "attempts": [{"kind": "request", "status": 200}]}
    recovered = {"ok": True, "result": {"verdict": "grasped"}}
    result = {"stop": "error", "error": "TimeoutError: SelectAction",
              "monitor_events": [broken, recovered], "monitor": recovered}
    failures = list(vla_failures(result))
    assert [event["service"] for event in failures] == ["vla", "monitor"]
    rec = Records(tmp_path, {}, name="vla")
    errors = []
    try:
        for event in failures:
            record_failure(rec, errors, event)
        assert len(errors) == 2
        assert len((rec.dir / "service_errors.jsonl").read_text().splitlines()) == 2
    finally:
        rec.close()
