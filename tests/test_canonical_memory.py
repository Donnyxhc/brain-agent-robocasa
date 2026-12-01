"""Fixed initial object names and one latest centre, without alias/point rows."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from hexashell.benches.robocasa.memory import PositionMemory
from hexashell.errors import Refused
from hexashell.benches.robocasa.proxy import Robot
from hexashell.runtime.episode import Settings
from test_benches import _open


def test_initial_names_reserve_na_rows_and_alias_measurements_overwrite_centres():
    m = PositionMemory('put strawberry on pancake')
    m.register_targets([
        dict(label='strawberry', role='object', query='red fruit', aliases=['berry']),
        dict(label='pancake', role='destination'),
    ], step=0)
    assert len(m.entries) == 2 and all(e['last_seen_xyz'] is None for e in m.entries.values())
    first = m.remember((1, 2, 3), step=0, label='berry', thing_id=11)
    again = m.remember((4, 5, 6), step=1, label='confirmed strawberry', memory_id=first, thing_id=12)
    assert first == again == 'm1'
    assert m.entries['m1']['label'] == 'strawberry' and m.entries['m1']['last_seen_xyz'] == [4, 5, 6]
    assert m.remember((7, 8, 9), step=2, label='confirmed strawberry', thing_id=13) == 'm1'
    assert m.remember((0, 0, 1), step=2, label='pancake', thing_id=14) == 'm2'
    assert len(m.entries) == 2
    assert 'confirmed strawberry' not in m.feedback()
    with pytest.raises(Refused, match='unregistered target'):
        m.remember((1, 2, 3), step=3, label='unlisted spoon', thing_id=15)
    with pytest.raises(Refused, match='centres only'):
        m.remember((1, 2, 3), step=3, label='strawberry', kind='surface_point')
    assert len(m.entries) == 2 and m.entries['m1']['last_seen_xyz'] == [7, 8, 9]


def test_same_type_objects_have_distinct_slots_and_ambiguous_alias_does_not_merge():
    m = PositionMemory('two cups')
    m.register_targets([dict(label='left cup', role='object', query='cup'),
                        dict(label='right cup', role='object', query='cup')], step=0)
    with pytest.raises(Refused, match='ambiguous'):
        m.resolve(label='cup')
    m.remember((1, 0, 1), step=0, label='cup', memory_id='m1', thing_id=1)
    m.remember((2, 0, 1), step=0, label='right cup', thing_id=2)
    assert m.entries['m1']['last_seen_xyz'] != m.entries['m2']['last_seen_xyz']


def test_real_initial_host_flow_keeps_canonical_name_and_ignores_named_pixel_probes():
    s, rec, pictures, out = _open(horizon=1200)
    import shutil
    try:
        s.card(Settings(skills=False))
        r = Robot(s.dispatch)
        report = r.localize_initial([
            dict(label='source box', role='object', query='red box', visible=False, reason='test'),
            dict(label='destination', role='destination', query='purple unicorn', visible=False, reason='hidden')])
        assert [t['memory_id'] for t in report['targets']] == ['m1', 'm2']
        assert report['targets'][1]['xyz'] is None
        found = r.find('left', 'red box')[0]
        r.measure(found, label='confirmed source', memory_id='m1')
        before = r.memory['entries'][0]['last_seen_xyz']
        px = r.to_pixel(before, 'left')
        r.to_world('left', px, label='source surface', role='object', memory_id='m1')
        entries = r.memory['entries']
        assert len(entries) == 2 and entries[0]['label'] == 'source box'
        assert entries[0]['last_seen_xyz'] == before and entries[1]['last_seen_xyz'] is None
    finally:
        s.close()
        rec.close()
        shutil.rmtree(out)


def test_failed_initial_search_later_fills_the_reserved_row_without_new_names():
    s, rec, pictures, out = _open(horizon=1200)
    import shutil
    from hexashell.robot.results import Thing
    try:
        s.card(Settings(skills=False))
        r = Robot(s.dispatch)
        original = s.host._measure
        s.host._measure = lambda *a, **k: Thing(id=0, label='hidden', found=False, why_missing='hidden')
        report = r.localize_initial([dict(label='source box', query='red box', role='object',
                                         visible=False, reason='hidden initially')])
        s.host._measure = original
        assert report['targets'][0]['memory_id'] == 'm1' and report['targets'][0]['xyz'] is None
        found = r.find('left', 'red box')[0]
        r.measure(found, label='confirmed source', memory_id='m1')
        assert len(r.memory['entries']) == 1
        assert r.memory['entries'][0]['label'] == 'source box'
        assert r.memory['entries'][0]['last_seen_xyz'] is not None
    finally:
        s.close()
        rec.close()
        shutil.rmtree(out)
