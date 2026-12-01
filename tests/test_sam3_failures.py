"""Service failures must survive caught tool exceptions and empty detections stay valid."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from hexashell.benches.session import ArmSession
from hexashell.errors import Refused
from hexashell.runtime.records import Records
from hexashell.vision.rgbd import DepthScene
from hexashell.vision.sam3_client import Sam3Error, Sam3Unavailable


@pytest.mark.parametrize('recover', [True, False])
def test_sam3_transient_timeouts_are_retried_before_reporting_failure(monkeypatch, recover):
    import httpx
    import hexashell.vision.sam3_client as module
    client = module.Sam3Client('http://unused.invalid')
    attempts = []
    def request(*args, **kwargs):
        attempts.append(1)
        if not recover or len(attempts) < 3:
            raise httpx.ReadTimeout('temporary')
        return httpx.Response(200, json={'ok': True})
    monkeypatch.setattr(client._http, 'request', request)
    monkeypatch.setattr(module.time, 'sleep', lambda *args: None)
    try:
        if recover:
            assert client.health()['ok'] is True
        else:
            with pytest.raises(Sam3Unavailable, match='after 3 attempts'):
                client.health()
        assert len(attempts) == 3 and client.stats['retries'] == 2
    finally:
        client.close()


@pytest.mark.parametrize('failure', [Sam3Unavailable('connection refused'), Sam3Error('server error', 500), None])
def test_segmentation_records_failures_even_if_caller_catches(failure, tmp_path):
    class Client:
        def health(self):
            return {'ok': True}

        def segment(self, image, **prompt):
            if failure:
                raise failure
            return []

        def close(self):
            pass

    rec = Records(tmp_path, {}, name='sam3')
    session = ArmSession.__new__(ArmSession)
    session.errors, session.rec = [], rec
    scene = DepthScene('fake', cams=['left'], check_cam=str, client=Client(), log=session._scene_event)
    view = SimpleNamespace(image=np.zeros((2, 2, 3), dtype=np.uint8), cam='left')
    try:
        if failure:
            # localize_initial can catch Refused and return normally.
            with pytest.raises(Refused):
                scene.segment(view, text='cup')
            assert len(session.errors) == 1
            row = json.loads((rec.dir / 'service_errors.jsonl').read_text())
            assert row['kind'] == 'sam3_request_failed'
            assert row['cam'] == 'left'
            assert row['status'] == failure.status
        else:
            assert scene.segment(view, text='cup') == []
            assert session.errors == []
            assert not (rec.dir / 'service_errors.jsonl').exists()
    finally:
        scene.close()
        rec.close()


def test_initialization_failure_is_persisted(tmp_path, monkeypatch):
    from hexashell.vision.sam3_client import Sam3Client

    def unavailable(self):
        raise Sam3Unavailable('connection refused')

    monkeypatch.setattr(Sam3Client, 'health', unavailable)
    rec = Records(tmp_path, {}, name='sam3')
    session = ArmSession.__new__(ArmSession)
    session.host_class = SimpleNamespace(cams=['left'], aliases={})
    session.errors, session.rec = [], rec
    try:
        assert session._scene(SimpleNamespace(sam3_url='http://127.0.0.1:18300')) is None
        assert 'perception unavailable' in session.errors[0]
        row = json.loads((rec.dir / 'service_errors.jsonl').read_text())
        assert row['phase'] == 'initialize'
        assert row['service'] == 'sam3'
    finally:
        rec.close()
