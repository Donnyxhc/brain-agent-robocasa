"""OpenAI Responses adapter for the runtime's Chat-shaped conversation.

Replay complete output items, including encrypted reasoning, with the next tool
result. This preserves the runtime's editable image window without remote state.
"""

from __future__ import annotations

import copy
import json
import time
from typing import Any

import httpx

from .llm import Gateway, _lines, _out_of_credit, _sse_data, _whole


def to_responses(messages: list[dict]) -> list[dict]:
    items = []
    for message in messages:
        role = message["role"]
        if role == "tool":
            items.append({"type": "function_call_output", "call_id": message["tool_call_id"],
                          "output": message.get("content") or ""})
            continue
        if role == "assistant" and "_blocks" in message:
            # The episode already archives opaque provider output in _blocks.
            items.extend(copy.deepcopy(message["_blocks"]))
            continue
        content = message.get("content") or ""
        if isinstance(content, str):
            content = [{"type": "text", "text": content}] if content else []
        parts = []
        for part in content:
            if part["type"] == "text":
                parts.append({"type": "output_text" if role == "assistant" else "input_text",
                              "text": part["text"]})
            elif part["type"] == "image_url":
                image = part["image_url"]
                converted = {"type": "input_image", "image_url": image["url"]}
                if image.get("detail"):
                    converted["detail"] = image["detail"]
                parts.append(converted)
            else:
                raise ValueError(f"unsupported Responses message content: {part['type']!r}")
        if parts:
            items.append({"type": "message", "role": role, "content": parts})
        for call in message.get("tool_calls") or []:
            function = call["function"]
            items.append({"type": "function_call", "call_id": call["id"],
                          "name": function["name"], "arguments": function["arguments"]})
    return items


def _failure_summary(event: dict[str, Any]) -> str:
    """Keep the failure fields ahead of metadata when the request log truncates to 500 chars."""
    response = event.get("response")
    if not isinstance(response, dict):
        response = event
    # Only allow diagnostic fields; never dump output, images or encrypted reasoning.
    details = {}
    error = event.get("error") or response.get("error")
    if isinstance(error, dict):
        for name in ("code", "message", "type", "param"):
            if error.get(name) is not None:
                details["error_" + name] = str(error[name])[:140]
    elif error:
        details["error"] = str(error)[:180]
    for name in ("code", "message", "param"):
        if event.get(name) is not None:
            details[name] = str(event[name])[:140]
    incomplete = response.get("incomplete_details")
    if isinstance(incomplete, dict) and incomplete.get("reason"):
        details["incomplete_reason"] = str(incomplete["reason"])[:100]
    context = {"event": event.get("type", "response"), "status": response.get("status"),
               **details, "response_id": response.get("id")}
    if not details:
        context["detail"] = "provider supplied no error code/message"
    return json.dumps(context, ensure_ascii=False)[:500]


def _failure_result(event: dict[str, Any]) -> tuple[int, Any, str]:
    problem = _failure_summary(event)
    response = event.get("response")
    if not isinstance(response, dict):
        response = event
    error = event.get("error") or response.get("error")
    error = error if isinstance(error, dict) else event
    if _out_of_credit(problem):
        status = 403
    elif (error.get("type") == "invalid_request_error"
          or error.get("code") in ("content_policy_violation", "content_filter")):
        # A provider refusal is not a transient transport failure. Surface it to
        # the caller without reissuing the same request or changing its route.
        status = 400
    else:
        status = 0
    return status, None, problem


def _as_chat(response: dict[str, Any]) -> tuple[int, Any, str | None]:
    status = response.get("status")
    if status not in ("completed", "incomplete") or response.get("error"):
        return _failure_result(response)
    output = response.get("output")
    if not isinstance(output, list):
        return 0, None, "Responses answer has no output item list"
    text, reasoning, calls = [], [], []
    for item in output:
        kind = item.get("type")
        if kind == "function_call":
            if not (item.get("call_id") and item.get("name")
                    and isinstance(item.get("arguments"), str)):
                return 0, None, "Responses answer contains a malformed function call"
            calls.append({"id": item["call_id"], "type": "function", "function": {
                "name": item["name"], "arguments": item["arguments"]}})
        elif kind == "message":
            for part in item.get("content") or []:
                if part.get("type") == "output_text":
                    text.append(part.get("text") or "")
                elif part.get("type") == "refusal":
                    text.append(part.get("refusal") or "")
        elif kind == "reasoning":
            reasoning.extend(p.get("text") or "" for p in item.get("summary") or [])
    message = {"role": "assistant", "content": "\n".join(text),
               "_blocks": copy.deepcopy(output)}
    if response.get("model"):
        message["model"] = response["model"]
    if calls:
        message["tool_calls"] = calls
    if reasoning:
        message["reasoning_content"] = "\n".join(reasoning)
    usage = response.get("usage") or {}
    mapped = {
        "prompt_tokens": usage.get("input_tokens", 0),
        "completion_tokens": usage.get("output_tokens", 0),
        "prompt_tokens_details": usage.get("input_tokens_details") or {},
        "completion_tokens_details": usage.get("output_tokens_details") or {},
    }
    finish = "length" if status == "incomplete" else ("tool_calls" if calls else "stop")
    return 200, {"choices": [{"message": message, "finish_reason": finish}], "usage": mapped}, None


class _ResponsePieces:
    def __init__(self):
        self.first_s = None
        self.response = None
        self.failure = None
        self.failed_response = None
        self.failure_has_detail = False

    def add(self, data):
        try:
            event = json.loads(data)
        except ValueError:
            return 0, None, f"unreadable Responses event: {data[:300]}"
        if not isinstance(event, dict):
            return 0, None, "Responses event must be an object"
        if event.get("type") in ("response.completed", "response.incomplete"):
            if self.failure is None:
                self.response = event.get("response")
        elif event.get("type") in ("error", "response.failed", "response.cancelled") or event.get("error"):
            # Some relays send response.failed(error=null), then a separate
            # error event with the actual cause. Keep the first response ID and
            # read the remaining events rather than losing that later error.
            if isinstance(event.get("response"), dict):
                self.failed_response = event["response"]
            elif self.failed_response is not None:
                event = dict(event, response=self.failed_response)
            response = event.get("response") or {}
            has_detail = bool(event.get("error") or response.get("error")
                              or event.get("code") or event.get("message"))
            if self.failure is None or has_detail and not self.failure_has_detail:
                self.failure = _failure_result(event)
                self.failure_has_detail = has_detail
            return self.failure
        return None

    def answer(self):
        if self.failure is not None:
            return self.failure
        if not isinstance(self.response, dict):
            return 0, None, "Responses stream broke off before its terminal event"
        status, data, problem = _as_chat(self.response)
        if status == 200:
            data["first_s"] = round(self.first_s or 0.0, 2)
        return status, data, problem


class ResponsesGateway(Gateway):
    pieces = _ResponsePieces

    def __init__(self, base_url, api_key, model, **kwargs):
        super().__init__(base_url, api_key, model, **kwargs)
        self.url = base_url.rstrip("/") + "/responses"

    def settings(self):
        settings = super().settings()
        settings.update(api="openai-responses", store=False)
        return settings

    def body(self, messages, tools):
        body = {"model": self.model, "input": to_responses(messages), "store": False,
                "include": ["reasoning.encrypted_content"]}
        if self.max_tokens:
            body["max_output_tokens"] = self.max_tokens
        if self.reasoning_effort:
            body["reasoning"] = {"effort": self.reasoning_effort}
        if tools:
            body["tools"] = [dict(type="function", **dict(tool["function"],
                             strict=tool["function"].get("strict", False))) for tool in tools]
            body["tool_choice"] = "auto"
        if self.stream:
            body["stream"] = True
        return body

    def _post(self, payload, timeout_s):
        status, data, problem = super()._post(payload, timeout_s)
        if status == 200 and isinstance(data, dict) and "choices" not in data:
            return _as_chat(data)
        return status, data, problem

    def _post_stream(self, payload, timeout_s):
        started = time.monotonic()
        pieces = self.pieces()
        try:
            with self._http.stream("POST", self.url, content=payload, timeout=timeout_s) as response:
                if response.status_code != 200 or "event-stream" not in response.headers.get("content-type", ""):
                    response.read()
                    return _whole(response)
                for data in _sse_data(_lines(response.iter_bytes())):
                    if pieces.response is not None:
                        if time.monotonic() - started > timeout_s:
                            break
                        continue  # drain the tail after the terminal Responses event
                    if data == "[DONE]":
                        if pieces.failure is not None:
                            break
                        continue
                    if pieces.first_s is None:
                        pieces.first_s = time.monotonic() - started
                    failed = pieces.add(data)
                    if failed and pieces.failure is None:
                        return failed
                    if time.monotonic() - started > timeout_s and pieces.response is None:
                        if pieces.failure is not None:
                            break
                        return 0, None, f"Responses answer was still coming after {timeout_s:.0f}s"
        except httpx.HTTPError as exc:
            if pieces.response is None and pieces.failure is None:
                return 0, None, f"{type(exc).__name__}: {exc}"
        return pieces.answer()
