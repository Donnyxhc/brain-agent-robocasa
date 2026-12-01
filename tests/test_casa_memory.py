"""Measured memory, fake RGB-D integration and actual conversation feedback; no GPU/API."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from hexashell.benches.robocasa.memory import PositionMemory
from hexashell.benches.robocasa.proxy import Robot
from hexashell.errors import Refused
from hexashell.kernel.host import CallFailed
from test_benches import _open


@pytest.fixture
def casa():
    session, rec, pictures, out = _open(horizon=1200)
    try:
        yield session, rec, pictures
    finally:
        session.close()
        rec.close()
        shutil.rmtree(out)


def test_memory_identity_miss_and_freshness():
    m = PositionMemory('put two mugs into the cabinet')
    a = m.remember((.8, .2, 1), step=0, label='mug', thing_id=1)
    b = m.remember((.8, -.2, 1), step=0, label='mug', thing_id=2)
    assert a != b
    m.sync(20)
    assert m.entries[a]['current_xyz'] is None
    assert m.entries[a]['last_seen_xyz'] == [.8, .2, 1]
    m.miss(a, step=20, cameras=['left'], reason='occluded?')
    assert m.entries[a]['status'] == 'not_detected'
    assert 'movement unconfirmed' in m.feedback()
    assert 'moved' not in m.entries[a]
    m.remember((.9, .3, .8), step=20, label='mug', memory_id=a, thing_id=3)
    assert m.entries[a]['last_seen_xyz'] == [.9, .3, .8]
    assert m.entries[a]['thing_ids'] == [1, 3]
    assert m.entries[a]['current_xyz'] == [.9, .3, .8]
    with pytest.raises(Refused, match='different instances'):
        m.validate(memory_id=a, thing_id=2)
    snap = m.snapshot()
    snap['entries'][0]['last_seen_xyz'][0] = 999
    assert m.entries[a]['last_seen_xyz'][0] == .9


def test_bounded_relevant_feedback_excludes_unrelated():
    m = PositionMemory('carry mug to shelf')
    m.remember((1, 2, 3), step=0, label='unrelated banana')
    assert m.feedback() == ''
    for i in range(30):
        m.remember((i, 0, 1), step=i, label=f'target {i}', role='object')
    text = m.feedback()
    assert len(text) <= 4200
    assert sum('current=' in line for line in text.splitlines()[1:]) <= 12
    assert 'unrelated banana' not in text
    assert 'more task-related entries' in text
    assert len(m.snapshot()['entries']) == 31


def test_visual_measurement_records_evidence_without_extra_observations(casa):
    s, rec, pictures = casa
    robot = Robot(s.dispatch)
    t = robot.measure('red box', label='source box', role='object')
    entries = robot.memory['entries']
    assert len(entries) == 1
    entry = entries[0]
    assert entry['label'] == 'source box' and entry['current_xyz'] == list(t.center)
    assert entry['evidence']['cameras'] == t.views
    assert entry['evidence']['masks'] and entry['last_seen_step'] == 0
    step, n_pictures = s.step, len(pictures)
    before = (rec.dir / 'events.jsonl').read_text()
    feedback = s.cell_feedback()
    assert 'source box' in feedback and 'current=N/A' not in feedback.split('\n', 1)[1]
    assert s.step == step and len(pictures) == n_pictures
    assert (rec.dir / 'events.jsonl').read_text() == before  # no SAM3/observe calls
    assert json.loads((rec.dir / 'scene_memory.json').read_text())['entries'][0]['last_seen_xyz'] == list(t.center)
    again = robot.measure(t)
    assert len(robot.memory['entries']) == 1 and again.id == t.id
    assert robot.memory['entries'][0]['label'] == 'source box'


def test_drive_keeps_fixed_frame_and_remeasurement_identity(casa):
    s, rec, pictures = casa
    r = Robot(s.dispatch)
    t = r.measure('red box')
    xyz = list(t.center)
    r.drive(-.05, .03, 8)
    entry = r.memory['entries'][0]
    assert entry['current_xyz'] is None and entry['last_seen_xyz'] == xyz
    assert 'current=N/A' in s.cell_feedback()
    again = r.measure(t)
    assert np.allclose(again.center, t.center, atol=.025)
    assert len(r.memory['entries']) == 1
    assert r.memory['entries'][0]['last_seen_step'] == s.step


def test_find_miss_retains_last_and_requires_explicit_identity(casa):
    s, rec, _ = casa
    r = Robot(s.dispatch)
    t = r.measure('red box')
    assert not r.find('left', 'purple unicorn', memory_id='m1')
    e = r.memory['entries'][0]
    assert e['current_xyz'] is None and e['last_seen_xyz'] == list(t.center)
    assert e['last_search']['cameras'] == ['left']
    assert e['status'] == 'not_detected'
    r.measure(t)
    assert r.memory['entries'][0]['current_xyz'] is not None
    assert len(r.memory['entries']) == 1


def test_failed_remeasure_retains_last(casa):
    s, rec, _ = casa
    r = Robot(s.dispatch)
    t = r.measure('red box')
    original = s.host.scene.measure
    from hexashell.robot.results import Thing
    s.host.scene.measure = lambda *a, **kw: Thing(id=0, label='red box', found=False, why_missing='hidden')
    try:
        assert not r.measure(t).found
    finally:
        s.host.scene.measure = original
    e = r.memory['entries'][0]
    assert e['last_seen_xyz'] == list(t.center) and e['current_xyz'] is None
    assert e['last_search']['reason'] == 'hidden'


def test_held_position_is_not_fabricated_and_release_relocalizes(casa):
    s, rec, _ = casa
    r = Robot(s.dispatch)
    t = r.measure('red box')
    original = list(t.center)
    r.goto((t.center[0], t.center[1], t.top + .08), pitch=90, yaw=t.grip_yaw, grip='open')
    r.goto((t.center[0], t.center[1], t.top - .03))
    assert r.gripper('close').holding
    r.goto(by=(0, .20, 0))
    assert r.memory['entries'][0]['last_seen_xyz'] == original
    r.gripper('open')
    assert 'released' in r.memory['entries'][0]['review']
    r.goto(by=(0, 0, .08))
    again = r.measure(t)
    assert again.id == t.id and again.center[1] > t.center[1] + .15
    assert len(r.memory['entries']) == 1
    e = r.memory['entries'][0]
    assert e['last_seen_xyz'] == list(again.center) and e['review'] is None


def test_drop_exception_invalidates_memory(casa):
    s, rec, _ = casa
    r = Robot(s.dispatch)
    t = r.measure('red box')
    s.host.scene.carried[t.id] = s.host._tcp().copy()
    s.host.holding, s.host.held_width = True, .05
    s.kitchen.width = 0
    with pytest.raises(CallFailed, match='slipped out'):
        r.goto(by=(0, 0, .02))
    e = s.host.memory.entries['m1']
    assert e['current_xyz'] is None and e['last_seen_xyz'] == list(t.center)
    assert 'possible grasp loss' in e['review']
    assert json.loads((rec.dir / 'scene_memory.json').read_text())['entries'][0]['current_xyz'] is None


def test_named_to_world_and_memory_without_sam(tmp_path):
    import fakes_casa as F
    from hexashell.runtime.records import Records
    from hexashell.runtime.episode import Settings
    s = F.FakeCasaSession(sam3=False)
    rec = Records(tmp_path, s.info)
    s.open(Settings(sam3_url=''), rec, lambda *args: None)
    try:
        r = Robot(s.dispatch)
        px = r.to_pixel((.72, -.05, .98), 'left')
        p = r.to_world('left', px)
        assert p.xyz is not None and r.memory['entries'] == []
        p = r.to_world('left', px, label='box top', role='object')
        assert r.memory['entries'] == []  # Pixel probes, named or not, never become centre memory.
        r.measure('red box', label='source box', role='object') if s.perception else None
        assert r.memory['entries'] == []
    finally:
        s.close()
        rec.close()


def test_scripted_memory_reaches_gpt_without_print_or_history_pictures(tmp_path, monkeypatch):
    import fakes
    import fakes_casa as F
    from hexashell.runtime import episode
    for key in list(os.environ):
        if key.startswith('HEXASHELL_'):
            monkeypatch.delenv(key)
    monkeypatch.setattr(fakes.ScriptedGateway, 'script', [
        [fakes.python_call("robot.localize_initial([{'label':'red box','role':'object',"
                           "'visible':False,'reason':'scripted text search'}])")],
        [fakes.python_call("robot.drive(-0.03)")],
        [fakes.finish_call('stuck', 'test complete')],
    ])
    monkeypatch.setattr(fakes.ScriptedGateway, 'seen', [])
    monkeypatch.setattr(episode, 'Gateway', fakes.ScriptedGateway)
    monkeypatch.setattr(episode.Settings, 'api_key', lambda self: 'unused-test-key')
    s = F.FakeCasaSession()
    ep = episode.Episode(s, episode.Settings(sam3_url='fake', ladder=False, max_turns=4,
                                            budget_s=600, cell_cpu_s=20, cell_idle_s=30), tmp_path)
    ep.run()
    folder = ep.rec.dir
    assert not ep.errors
    cells = [json.loads(line) for line in (folder / 'cells.jsonl').read_text().splitlines()]
    assert 'Position memory' in cells[0]['feedback']
    assert 'current=N/A' in cells[1]['feedback']
    seen = json.dumps(fakes.ScriptedGateway.seen[-1])
    assert 'Position memory' in seen and 'current=N/A' in seen
    # Only one automatic table reaches the gateway; both full cell snapshots stay on disk.
    assert seen.count('Position memory (fixed start frame') == 1
    assert all('Position memory (fixed start frame' not in m.get('content', '')
               for m in fakes.ScriptedGateway.seen[-1] if m['role'] == 'tool')
    snapshot = json.loads((folder / 'scene_memory.json').read_text())
    assert snapshot['coordinate_frame'] == 'start' and len(snapshot['entries']) == 1
    # Only initial pictures: no look(), no pictures added by memory feedback.
    assert len(list((folder / 'pictures').iterdir())) == 3
    transcript = (folder / 'transcript.json').read_text()
    assert 'Position memory' in transcript


def test_snapshot_step_keeps_advancing_and_surface_points_do_not_replace_centres(tmp_path):
    from hexashell.runtime.records import Records
    rec = Records(tmp_path, {"task_name": "test"})
    try:
        m = PositionMemory("red mug", rec)
        m.remember((1, 0, 1), step=0, label="red mug", thing_id=1)
        m.sync(10)
        m.sync(20)
        snap = json.loads((rec.dir / "scene_memory.json").read_text())
        assert snap["step"] == 20 and snap["entries"][0]["last_seen_step"] == 0
        with pytest.raises(Refused, match="centres only"):
            m.remember((1, 0, 1.1), step=20, label="mug top", memory_id="m1", kind="surface_point")
        assert m.entries["m1"]["last_seen_xyz"] == [1, 0, 1]
        m.remember((2, 0, 1), step=20, label="red plate")
        assert not m.entries["m2"]["relevant"]  # colour alone must not make a task target
    finally:
        rec.close()
