import json
import time

import pytest

from hexashell.runtime.llm import Gateway, GatewayError


ERROR = "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead."
OK = {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}


def test_token_limit_negotiation_preserves_request_and_future_calls():
    gateway = Gateway("https://example.invalid", "test", "m", retries=0)
    responses = iter([(400, None, ERROR), (200, OK, None), (200, OK, None)])
    bodies = []

    def post(payload, timeout):
        bodies.append(json.loads(payload))
        return next(responses)

    gateway._post = post
    try:
        messages = [{"role": "user", "content": "hello"}]
        first = gateway.ask(messages, [], deadline=time.monotonic() + 10)
        second = gateway.ask(messages, [], deadline=time.monotonic() + 10)
        assert first.text == second.text == "OK"
        assert first.attempts == 2 and second.attempts == 1
        original = bodies[0].copy()
        original["max_completion_tokens"] = original.pop("max_tokens")
        assert bodies[1] == bodies[2] == original
        assert original["max_completion_tokens"] == 8192
        assert original["stream"] is True
    finally:
        gateway.close()


@pytest.mark.parametrize("status,error", [
    (401, ERROR),
    (400, "unsupported max_tokens value"),
    (400, "Unsupported parameter: reasoning_effort"),
])
def test_other_rejections_are_not_retried(status, error):
    gateway = Gateway("https://example.invalid", "test", "m", retries=0)
    bodies = []

    def post(payload, timeout):
        bodies.append(json.loads(payload))
        return status, None, error

    gateway._post = post
    try:
        with pytest.raises(GatewayError):
            gateway.ask([], [], deadline=time.monotonic() + 10)
        assert len(bodies) == 1
    finally:
        gateway.close()


def test_token_limit_compatibility_rejection_is_not_an_infinite_retry():
    gateway = Gateway("https://example.invalid", "test", "m", retries=0)
    bodies = []

    def post(payload, timeout):
        bodies.append(json.loads(payload))
        return 400, None, ERROR

    gateway._post = post
    try:
        with pytest.raises(GatewayError):
            gateway.ask([], [], deadline=time.monotonic() + 10)
        assert len(bodies) == 2
    finally:
        gateway.close()
