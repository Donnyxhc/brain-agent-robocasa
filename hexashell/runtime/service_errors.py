"""Small, durable records for service failures that retries did not recover."""


def request_failure(event, service="planner"):
    if event.get("kind") != "request":
        return None
    if "error" not in event and event.get("status") == 200:
        return None
    return dict(kind="service_request_failed", service=service, phase="request",
                status=event.get("status"), attempt=event.get("attempt"),
                seconds=event.get("seconds"),
                error=event.get("error") or f"HTTP {event.get('status', 'unknown')}")


def record_failure(rec, errors, event):
    """Flush before returning to the caller, so live viewers and interrupted runs see it."""
    message = f"{event['service'].upper()} {event.get('phase', 'request')} failed: {event['error']}"
    if message not in errors:
        errors.append(message)
    rec._append("service_errors.jsonl", event)
    rec.event(event)


def vla_failures(result):
    """Expected visual review is normal; a broken request or controller is not."""
    if result.get("stop") == "error" or result.get("error"):
        yield dict(kind="service_request_failed", service="vla", phase="run_vla",
                   error=result.get("error") or "VLA controller failed")
    for note in result.get("notes", []):
        if str(note).startswith("Policy cleanup failed:"):
            yield dict(kind="service_request_failed", service="vla", phase="cleanup", error=note)
    reviews = list(result.get("monitor_events") or [])
    last = result.get("monitor")
    if last and last not in reviews:
        reviews.append(last)
    for review in reviews:
        if review.get("ok") is False or review.get("error"):
            yield dict(kind="service_request_failed", service="monitor",
                       phase=review.get("checkpoint") or review.get("event_type") or "review",
                       step=review.get("step"), error=review.get("error") or "Monitor evaluation failed")
