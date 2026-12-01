import copy
import json
import time

import numpy as np
import pytest

from hexashell.runtime.conversation import Conversation
from hexashell.runtime.llm import GatewayError
from hexashell.runtime.responses import ResponsesGateway
from test_llm import FakeGateway, JSON, SSE, _events, _same


TOOLS = [{"type": "function", "function": {
    "name": "python", "description": "Run Python", "parameters": {
        "type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}}}]
REASON = {"id": "rs_1", "type": "reasoning", "summary": [{"type": "summary_text", "text": "Inspect scene"}],
          "encrypted_content": "opaque-encrypted-reasoning"}
OUTPUT = [REASON,
          {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed", "phase": "commentary",
           "content": [{"type": "output_text", "text": "Looking now", "annotations": []}]},
          {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "python",
           "arguments": '{"code":"robot.look()"}', "status": "completed"}]
RESPONSE = {"object": "response", "model": "gpt-6-astra", "status": "completed", "output": OUTPUT,
            "usage": {"input_tokens": 100, "output_tokens": 50, "input_tokens_details": {"cached_tokens": 20},
                      "output_tokens_details": {"reasoning_tokens": 30}}}


def whole(response):
    return 200, JSON, [json.dumps(response).encode()]


def streamed(response):
    event = "response.incomplete" if response["status"] == "incomplete" else "response.completed"
    return 200, SSE, _events(
        {"type": "response.created", "response": {"status": "in_progress"}},
        {"type": "response.output_text.delta", "delta": "Looking now"},
        {"type": event, "response": response})


def test_stream_and_whole_responses_match():
    fake = FakeGateway()
    a = ResponsesGateway(fake.url, "test", "gpt-6-astra", reasoning_effort="xhigh")
    b = ResponsesGateway(fake.url, "test", "gpt-6-astra", reasoning_effort="xhigh", stream=False)
    try:
        assert a.url.endswith("/v1/responses")
        fake.script[:] = [streamed(RESPONSE), whole(RESPONSE), whole(RESPONSE)]
        streamed_reply = a.ask([{"role": "user", "content": "look"}], TOOLS, deadline=time.monotonic() + 10)
        whole_reply = b.ask([{"role": "user", "content": "look"}], TOOLS, deadline=time.monotonic() + 10)
        fallback_reply = a.ask([{"role": "user", "content": "look"}], TOOLS, deadline=time.monotonic() + 10)
        _same(streamed_reply, whole_reply)
        _same(fallback_reply, whole_reply)
        assert streamed_reply.calls[0]["id"] == "call_1"
        assert streamed_reply.reasoning == "Inspect scene"
        assert streamed_reply.usage == {"prompt": 100, "completion": 50, "cached": 20, "reasoning": 30}
        assert streamed_reply.raw_message["_blocks"] == OUTPUT
        body = fake.bodies[0]
        assert body["reasoning"] == {"effort": "xhigh"}
        assert body["max_output_tokens"] == 8192
        assert body["store"] is False
        assert body["include"] == ["reasoning.encrypted_content"]
        assert body["tools"][0]["name"] == "python"
        assert body["tools"][0]["strict"] is False
        assert not {"messages", "max_tokens", "reasoning_effort", "stream_options"} & body.keys()
        assert body["stream"] is True
        assert "stream" not in fake.bodies[1]
    finally:
        a.close()
        b.close()
        fake.close()


def test_image_tool_output_and_reasoning_replay_survive_second_turn():
    fake = FakeGateway()
    gateway = ResponsesGateway(fake.url, "test", "m")
    conversation = Conversation("rules")
    conversation.user("Inspect", [conversation.picture(np.zeros((4, 4, 3), dtype="uint8"), "camera")])
    try:
        fake.script[:] = [streamed(RESPONSE), streamed(RESPONSE)]
        reply = gateway.ask(conversation.wire(), TOOLS, deadline=time.monotonic() + 10)
        conversation.assistant(reply.text, reply.calls, reply.raw_message["_blocks"])
        conversation.tool("call_1", "tool stdout\nmemory", replaceable_feedback="memory")
        gateway.ask(conversation.wire(), TOOLS, deadline=time.monotonic() + 10)
        body = fake.bodies[1]
        assert body["input"][0]["content"] == [{"type": "input_text", "text": "rules"}]
        assert body["input"][1]["content"][-1]["type"] == "input_image"
        assert body["input"][1]["content"][-1]["image_url"].startswith("data:image/jpeg;base64,")
        assert body["input"][2:5] == OUTPUT
        assert body["input"][5] == {"type": "function_call_output", "call_id": "call_1", "output": "tool stdout"}
        assert "CURRENT POSITION MEMORY" in body["input"][6]["content"][0]["text"]
        assert "previous_response_id" not in body
        assert conversation.messages[2]["_blocks"] == OUTPUT
    finally:
        gateway.close()
        fake.close()


def test_incomplete_response_retains_length_and_usage():
    fake = FakeGateway()
    gateway = ResponsesGateway(fake.url, "test", "m")
    response = copy.deepcopy(RESPONSE)
    response.update(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
    try:
        fake.script[:] = [streamed(response)]
        reply = gateway.ask([], [], deadline=time.monotonic() + 10)
        assert reply.finish_reason == "length"
        assert reply.usage["completion"] == 50
    finally:
        gateway.close()
        fake.close()


@pytest.mark.parametrize("events", [
    [{"type": "response.function_call_arguments.delta", "delta": '{"code":"robot.look()"}'}],
    [{"type": "response.failed", "response": {"error": {"message": "upstream failed"}}}],
    [{"type": "error", "message": "upstream failed"}],
])
def test_unfinished_or_failed_stream_never_returns_executable_calls(events):
    fake = FakeGateway()
    gateway = ResponsesGateway(fake.url, "test", "m", retries=0)
    try:
        fake.script[:] = [(200, SSE, _events(*events))]
        with pytest.raises(GatewayError):
            gateway.ask([], TOOLS, deadline=time.monotonic() + 10)
    finally:
        gateway.close()
        fake.close()


def test_existing_chat_history_can_be_converted_without_provider_blocks():
    gateway = ResponsesGateway("https://example.invalid/v1", "test", "m")
    try:
        body = gateway.body([
            {"role": "assistant", "content": "look", "tool_calls": [{"id": "call_1", "function": {
                "name": "python", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": "OK"},
        ], TOOLS)
        assert body["input"][0]["content"][0]["type"] == "output_text"
        assert body["input"][1]["type"] == "function_call"
        assert body["input"][2]["type"] == "function_call_output"
    finally:
        gateway.close()


def test_terminal_response_survives_broken_stream_tail():
    fake = FakeGateway()
    gateway = ResponsesGateway(fake.url, "test", "m", retries=0)
    try:
        status, kind, pieces = streamed(RESPONSE)
        fake.script[:] = [(status, kind, pieces, sum(map(len, pieces)) + 100)]
        reply = gateway.ask([], TOOLS, deadline=time.monotonic() + 10)
        assert reply.calls[0]["id"] == "call_1"
        assert reply.attempts == 1
    finally:
        gateway.close()
        fake.close()


def test_episode_selects_responses_from_settings(monkeypatch):
    import shutil
    import fakes
    from hexashell.runtime import responses
    from test_runtime import _run_scripted

    monkeypatch.setattr(responses, "ResponsesGateway", fakes.ScriptedGateway)
    folder, verdict, seen = _run_scripted([[fakes.finish_call()]], env={
        "HEXASHELL_API": "responses", "HEXASHELL_API_KEY_FILE": "", "OPENAI_API_KEY": "test-placeholder"})
    try:
        result = json.loads((folder / "result.json").read_text())
        assert result["end"] == "finish"
        assert result["settings"]["api"] == "responses"
        assert len(seen) == 1
    finally:
        shutil.rmtree(folder.parent)
