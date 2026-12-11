"""Shared native Hook response dialect used by the supported Harnesses."""

from agent_brain_client.adapters.platforms.processes import (
    designate_event as designate_event,
    emit as emit,
    remaining_hook_time,
)
from agent_brain_client.application.memory.context import injectable_context


CODEBUDDY_HOOK_REQUEST_SECONDS = 29.4
# Leave room for the failed-recall receipt and the native output flush.
_OUTPUT_RESERVE_SECONDS = 0.75


def remaining_request_seconds(seconds):
    remaining = remaining_hook_time(legacy=True)
    if remaining is not None:
        # CodeBuddy starts its existing local-work control before reading the
        # event. Keep its original allowance for Stop and SessionStart.
        seconds = min(seconds, remaining - 0.04)
    return max(0, seconds)


def recall_within_hook(recall, *args, **kwargs):
    remaining = remaining_hook_time()
    if remaining is None:
        return recall(*args, **kwargs)
    from agent_brain_client.application.control import RequestControl, RequestStopped, request_timeout

    seconds = remaining - _OUTPUT_RESERVE_SECONDS
    if seconds <= 0:
        raise RequestStopped("request_deadline_exceeded")
    # This controls local cancellation and sockets. The recall protocol's
    # timeoutMs still belongs to the caller/Server and is unchanged.
    control = RequestControl(request_timeout(seconds))
    try:
        with control.activate():
            return recall(*args, **kwargs)
    finally:
        control.close()


def hook_context(kind, items):
    context = injectable_context(items)
    if not context:
        return {}
    return {
        "hookSpecificOutput": {
            "hookEventName": kind,
            "additionalContext": context,
        }
    }
