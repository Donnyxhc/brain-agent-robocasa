"""Initial visual inventory: enforced ordering, persistence and normal later memory."""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from hexashell.benches.robocasa.proxy import Robot
from hexashell.kernel.host import CallFailed
from hexashell.runtime.episode import Settings
from test_benches import _open


@pytest.fixture
def initial():
    s, rec, pictures, out = _open(horizon=1200)
    s.card(Settings(skills=False))  # same point in the real episode lifecycle
    try:
        yield s, Robot(s.dispatch), rec, pictures
    finally:
        s.close()
        rec.close()
        shutil.rmtree(out)


def unseen(label, role='object'):
    return dict(label=label, role=role, visible=False, reason='not confidently identified initially')


@pytest.mark.parametrize('name,args,kwargs', [
    ('goto', (), {'by': (0, 0, .02)}), ('drive', (), {'forward': .03}),
    ('gripper', ('close',), {}), ('home', (), {}), ('wait', (1,), {}),
    ('arc', ((0, 0, 1), 10), {}), ('push_arc', ((0, 0, 1), 10), {}),
    ('rim_pick', ((.6, 0, 1),), {}),
])
def test_motion_refused_without_consuming_steps(initial, name, args, kwargs):
    s, r, rec, _ = initial
    before = list(s.kitchen.ops)
    with pytest.raises(CallFailed, match='Initial localization required'):
        s.dispatch(name, args, kwargs)
    assert s.step == 0 and s.kitchen.ops == before
    assert 'PENDING' in s.cell_feedback()
    assert json.loads((rec.dir / 'initial_localization.json').read_text())['status'] == 'pending'
    assert r.state().step == 0
    assert r.goto(by=(0, 0, .02), dry_run=True).dry_run  # preview does not move
    assert s.step == 0


def test_pixel_inventory_and_unseen_failure_are_saved_before_motion(initial):
    s, r, rec, pictures = initial
    import numpy as np
    mask = r.find('left', 'red box')[0]
    ys, xs = np.nonzero(mask.pixels)
    at = len(xs) // 2
    xy = [int(xs[at]), int(ys[at])]
    n_pictures = len(pictures)
    report = r.localize_initial([
        dict(label='source red box', query='red box', role='object', visible=True, cam='left', xy=list(xy)),
        unseen('purple unicorn', 'destination'),
    ])
    assert report['status'] == 'complete' and s.step == 0 and len(pictures) == n_pictures
    first, missed = report['targets']
    assert first['status'] == 'localized' and first['memory_id'] == 'm1'
    assert first['attempts'][0]['mode'] == 'pixel' and first['attempts'][0]['found']
    assert missed['status'] == 'not_localized' and missed['xyz'] is None
    assert missed['attempts'][0]['mode'] == 'text'
    disk = json.loads((rec.dir / 'initial_localization.json').read_text())
    assert disk == report and len(disk['targets']) == 2
    m = r.memory['entries'][0]
    assert m['last_seen_step'] == 0 and m['last_seen_xyz'] == first['xyz']
    r.drive(-.03)
    assert s.step > 0
    assert r.memory['entries'][0]['current_xyz'] is None
    assert r.memory['entries'][0]['last_seen_xyz'] == first['xyz']
    assert 'PENDING' not in s.cell_feedback()
    assert json.loads((rec.dir / 'initial_localization.json').read_text()) == disk
    assert r.measure('red box').found  # no second mandatory scan


def test_visible_pixel_failure_falls_back_to_text(initial, monkeypatch):
    s, r, rec, _ = initial
    from hexashell.robot.results import Thing
    original = s.host._measure
    def measure(target, **kwargs):
        if not isinstance(target, str):
            return Thing(id=0, label='pixel candidate', found=False, why_missing='no mask at selected pixel')
        return original(target, **kwargs)
    monkeypatch.setattr(s.host, '_measure', measure)
    report = r.localize_initial([dict(label='red box', role='object', visible=True,
                                     cam='left', xy=[1, 1])])
    target = report['targets'][0]
    assert [a['mode'] for a in target['attempts']] == ['pixel', 'text']
    assert target['status'] == 'localized' and target['attempts'][1]['found']
    assert s.step == 0


@pytest.mark.parametrize('targets', [[], [dict(label='red box', role='object', visible=True)],
    [dict(label='red box', role='object', visible=False)],
    [dict(label='red box', role='object', visible=True, cam='left', xy=[9999, 2])],
    [unseen('red box'), unseen('red box')]])
def test_malformed_list_does_not_unlock_or_measure(initial, targets):
    s, r, rec, _ = initial
    with pytest.raises(CallFailed):
        r.localize_initial(targets)
    assert r.memory['entries'] == []
    with pytest.raises(CallFailed, match='Initial localization required'):
        r.drive(.01)
    assert s.step == 0


def test_missing_sam_records_failures_but_does_not_deadlock(tmp_path):
    import fakes_casa as F
    from hexashell.runtime.records import Records
    s = F.FakeCasaSession(sam3=False)
    rec = Records(tmp_path, s.info)
    s.open(Settings(sam3_url=''), rec, lambda *args: None)
    try:
        s.card(Settings(skills=False))
        r = Robot(s.dispatch)
        report = r.localize_initial([unseen('red box')])
        assert report['status'] == 'complete' and report['targets'][0]['xyz'] is None
        assert 'no SAM3' in report['targets'][0]['attempts'][0]['reason']
        r.drive(-.01)
        with pytest.raises(CallFailed, match='already completed'):
            r.localize_initial([unseen('red box')])
    finally:
        s.close()
        rec.close()


def test_all_robocasa_tools_have_viewer_group():
    import re
    from hexashell.benches.robocasa.host import PUBLIC
    source = (ROOT / 'result_viewer/app.js').read_text()
    groups = source.split('const toolGroups = {', 1)[1].split('\n};', 1)[0]
    assert '"localize_initial"' in groups
    assert set(PUBLIC) <= set(re.findall(r'"([a-z_]+)"', groups))
