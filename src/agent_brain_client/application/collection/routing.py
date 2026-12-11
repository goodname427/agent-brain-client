"""Shared source admission and per-project delegation, independent of a Harness."""

from dataclasses import dataclass
from typing import Protocol
from agent_brain_client.domain.scopes import ordinary_drive_path, within, select


@dataclass(frozen=True)
class HookRoute:
    capture: str | None = None
    recall: str | None = None
    status: str = "outside-approved-source"


@dataclass(frozen=True)
class ProjectHookRegistration:
    settings: str
    pin: str
    mode: str
    active: bool


class OriginPorts(Protocol):
    def approved(self, value: dict) -> bool: ...
    def canonical(self, cwd: str) -> str: ...
    def discover(self, cwd: str) -> dict: ...


def eligible(value, cwd, *, ports: OriginPorts, prompt=False):
    if not ports.approved(value):
        return None
    scope = value["scope"]
    canonical = ports.canonical(cwd)
    if any(within(canonical, denied) for denied in scope["exclude_roots"]):
        return None
    if not (scope.get("all_projects") or scope.get("all_non_projects")) and not any(
        within(canonical, root)
        for root in [
            *[item["root"] for item in scope["include_roots"]],
            *scope["non_project_roots"],
        ]
    ):
        return None
    local = ports.discover(cwd)
    if select(scope, local) is not None or prompt and select(scope, local, recall=True) is not None:
        return local
    return None


def _legacy_projects(value, local):
    cwd = ordinary_drive_path(local["cwd"])
    return (
        row for row in value.get("legacy_projects", ())
        if ordinary_drive_path(row["root"]) == cwd
    )


def delegated_project(value, local):
    return next(
        (row for row in _legacy_projects(value, local) if row.get("capture_delegated", True)),
        None,
    )


def project_hook_route(mode, *, active):
    if not active:
        return HookRoute(status="retained-project-source-stopped")
    capture = "project" if mode in ("codex-hooks", "codex-project") else None
    return HookRoute(capture, "project", "project-source-delegated")


def global_hook_route(value, local, harness, *, source_active, registration):
    home, cwd = value["device_home"], local["cwd"]
    if not source_active(home, cwd, harness):
        return HookRoute(status="retained-project-source-stopped")
    if harness == "codex" and delegated_project(value, local) is not None:
        # The legacy table predates host keys and belongs exclusively to Codex.
        return HookRoute("project", "project", "project-source-delegated")

    registered = registration(home, cwd, harness)
    if registered is not None:
        # Handover stopped the original binding. A re-enabled Hook can own
        # its events again even when its settings pin still matches the row.
        retired = harness == "codex" and not registered.active and any(
            not row.get("capture_delegated", True)
            and ordinary_drive_path(row.get("settings")) == ordinary_drive_path(registered.settings)
            and row.get("settings_sha256", registered.pin) == registered.pin
            for row in _legacy_projects(value, local)
        )
        if not retired:
            return project_hook_route(registered.mode, active=registered.active)

    scope = value["scope"]
    return HookRoute(
        "global" if select(scope, local) is not None else None,
        "global" if select(scope, local, recall=True) is not None else None,
    )
