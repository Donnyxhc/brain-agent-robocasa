"""A provider failure must remain identifiable after the runtime's 500-character log limit."""
import json
import time

import pytest

from hexashell.runtime.llm import GatewayError
from hexashell.runtime.responses import ResponsesGateway, _ResponsePieces, _as_chat
from test_llm import FakeGateway, SSE, _events


def test_nested_failure_is_not_hidden_by_provider_metadata():
    event = {"response": {"metadata": {"padding": "x" * 2000},
                          "output": [{"encrypted_content": "do-not-log"}],
                          "id": "resp_diagnostic", "status": "failed",
                          "error": {"code": "upstream_error", "message": "provider rejected request"}},
             "type": "response.failed"}
    status, data, problem = _ResponsePieces().add(json.dumps(event))
    assert status == 0 and data is None
    assert len(problem) <= 500
    for expected in ('response.failed', 'upstream_error', 'provider rejected request', 'resp_diagnostic'):
        assert expected in problem
    assert 'padding' not in problem and 'do-not-log' not in problem


def test_null_nested_error_still_identifies_failure_event():
    event = {"response": {"output": [], "error": None, "status": "failed", "id": "resp_empty"},
             "type": "response.failed"}
    status, data, problem = _ResponsePieces().add(json.dumps(event))
    assert status == 0 and data is None
    assert 'response.failed' in problem and 'provider supplied no error code/message' in problem


def test_whole_billing_error_keeps_billing_classification():
    status, data, problem = _as_chat({"status": "failed", "error": {"code": "insufficient_quota",
                                      "message": "out of credit"}, "id": "resp_billing"})
    assert status == 403 and data is None
    assert 'insufficient_quota' in problem


def test_top_level_stream_error_keeps_message():
    status, data, problem = _ResponsePieces().add(json.dumps(
        {"type": "error", "code": "rate_limit_exceeded", "message": "retry later"}))
    assert status == 0 and data is None
    assert 'rate_limit_exceeded' in problem and 'retry later' in problem


POLICY_ERROR = {'type': 'error', 'error': {'type': 'invalid_request_error',
                'code': 'content_policy_violation',
                'message': 'Image processing blocked due to content policy violation.', 'param': 'input'}}
FAILED = {'type': 'response.failed', 'response': {'status': 'failed', 'error': None,
                                                'id': 'resp_failed_image', 'output': []}}


def test_later_error_explains_failed_response_without_losing_id():
    pieces = _ResponsePieces()
    pieces.add(json.dumps(FAILED))
    pieces.add(json.dumps(POLICY_ERROR))
    status, data, problem = pieces.answer()
    assert status == 400 and data is None
    assert 'content_policy_violation' in problem and 'resp_failed_image' in problem
    # A contradictory terminal event cannot make a rejected stream executable.
    pieces.add(json.dumps({'type': 'response.completed', 'response': {'status': 'completed', 'output': []}}))
    assert pieces.answer() == (status, data, problem)


@pytest.mark.parametrize('broken_tail', [False, True])
def test_stream_policy_error_is_not_retried_or_switched_to_nonstream(broken_tail):
    fake = FakeGateway()
    gateway = ResponsesGateway(fake.url, 'test', 'm', retries=10)
    try:
        chunks = _events(FAILED, POLICY_ERROR)
        script = (200, SSE, chunks)
        if broken_tail:
            script += (sum(map(len, chunks)) + 100,)
        fake.script[:] = [script]
        with pytest.raises(GatewayError, match='content_policy_violation') as caught:
            gateway.ask([], [], deadline=time.monotonic() + 10)
        assert caught.value.kind == 'refused' and caught.value.status == 400
        assert len(fake.bodies) == 1 and fake.bodies[0]['stream'] is True
    finally:
        gateway.close()
        fake.close()


def test_whole_policy_failure_has_same_nonretryable_classification():
    status, data, problem = _as_chat(dict(status='failed', error=POLICY_ERROR['error'], id='resp_whole'))
    assert status == 400 and data is None and 'content_policy_violation' in problem
