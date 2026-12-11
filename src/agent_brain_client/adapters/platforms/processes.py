"""Process controls for native commands and Hook output."""

from contextlib import contextmanager
from contextvars import ContextVar
import json
import math
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from agent_brain_client.application.control import current_request, request_timeout


def controlled_run(runner, command, **kwargs):
    """Read-only helper invocation; unchanged runner for pairing and writes."""
    control = current_request()
    if control is None or runner is not subprocess.run:
        return runner(command, **kwargs)
    control.check()
    options = dict(kwargs)
    data = options.pop("input", None)
    timeout = request_timeout(options.pop("timeout"))
    options.pop("capture_output")
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **options,
    ) as process:
        control.register(lambda: process.kill() if process.poll() is None else None)
        try:
            stdout, stderr = process.communicate(data, timeout=timeout)
        except subprocess.TimeoutExpired:
            control.cancel("request_deadline_exceeded")
            process.kill()
            process.communicate()
            control.check()
            raise
        control.check()
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


# The shortest native host configuration allows 30 seconds for prompt submit.
SUBMIT_HOOK_SECONDS = 28
_native_output = ContextVar("native_hook_output", default=None)


def hook_start_elapsed(started):
    try:
        elapsed = time.monotonic() - float(started)
    except ValueError:
        return None
    return elapsed if math.isfinite(elapsed) and elapsed >= 0 else None


def submit_hook_remaining(launcher_elapsed, verifier_elapsed):
    if launcher_elapsed is None:
        # The fixed command predates clock handoff. Account for its usual
        # platform overhead if the process start time cannot be read.
        launcher_elapsed = verifier_elapsed + (0.85 if os.name == "nt" else 0.35)
    return max(0, SUBMIT_HOOK_SECONDS - max(launcher_elapsed, verifier_elapsed))


def emit(output):
    binding = _native_output.get()
    if binding is None:
        print(json.dumps(output, ensure_ascii=False), flush=True)
        return True
    return binding.write(output)


def designate_event(kind):
    binding = _native_output.get()
    if binding is not None:
        binding.designate(kind)


def remaining_hook_time(*, legacy=False):
    binding = _native_output.get()
    if binding is None:
        return None
    deadline = binding.legacy_deadline if legacy else binding.deadline()
    return deadline - time.monotonic()


@contextmanager
def native_output_deadline(seconds, *, other_event_seconds=None):
    """In a finite Hook process, bound non-cooperative I/O and exit once."""
    started = time.monotonic()
    deadline = started + seconds
    other_deadline = started + other_event_seconds if other_event_seconds is not None else deadline
    output_lock = threading.Lock()
    timer_lock = threading.Lock()
    written = False
    confirmed = False

    def write(output):
        nonlocal written, confirmed
        with output_lock:
            if written or time.monotonic() >= deadline:
                return False
            print(json.dumps(output, ensure_ascii=False), flush=True)
            written = True
            confirmed = time.monotonic() < deadline
            return confirmed

    def report_timeout(elapsed_ms):
        output_unconfirmed = True
        if output_lock.acquire(blocking=False):
            try:
                output_unconfirmed = not confirmed
                if not written:
                    print("{}", flush=True)
            finally:
                output_lock.release()
        print(json.dumps({"operation": "native-hook-deadline",
                          "elapsed_ms": elapsed_ms, "output_unconfirmed": output_unconfirmed}),
              file=sys.stderr, flush=True)

    def expire(expected):
        with timer_lock:
            if expected != deadline:
                return
        elapsed_ms = round((time.monotonic() - started) * 1000, 3)
        try:
            # A host can stop reading either pipe. Reporting gets a fixed
            # opportunity to finish, independently of the hard process exit.
            reporter = threading.Thread(target=report_timeout, args=(elapsed_ms,), daemon=True)
            reporter.start()
            reporter.join(timeout=0.03)
        finally:
            # Durable writes already use the Client's ordinary crash recovery.
            os._exit(0)

    def arm(delay):
        timer = threading.Timer(delay, expire, args=(deadline,))
        timer.daemon = True
        timer.start()
        return timer

    def designate(kind):
        nonlocal timer, deadline
        if kind not in ("Stop", "SessionStart") or other_deadline == deadline:
            return
        with timer_lock:
            now = time.monotonic()
            if now >= deadline:
                return
            timer.cancel()
            deadline = other_deadline
            timer = arm(max(0, deadline - now))

    if seconds <= 0:
        expire(deadline)
    token = _native_output.set(SimpleNamespace(
        write=write, designate=designate, legacy_deadline=other_deadline,
        deadline=lambda: deadline,
    ))
    timer = arm(seconds)
    try:
        yield
    finally:
        timer.cancel()
        _native_output.reset(token)
