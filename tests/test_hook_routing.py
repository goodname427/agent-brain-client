"""Run installed Hook dispatch with isolated bindings and synthetic capture/recall."""

from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent_brain_client.adapters.harnesses.codebuddy import events, project_configuration, transcript
from agent_brain_client.adapters.installation import launcher_update
from agent_brain_client.adapters.platforms.filesystem import private_directory
from agent_brain_client.adapters.storage import metadata, project_settings
from agent_brain_client.domain.scopes import digest
from agent_brain_client.runtime import collection, host_binding, project_memory


@unittest.skipUnless(sys.platform in ("darwin", "win32"), "Native Client filesystem required")
class NativeHookRouting(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(temp).resolve() / "device"
        self.root = self.home / "project"
        private_directory(self.root / ".git")
        self.settings = {}
        scope = {
            "schema": 1, "profile_id": "a" * 32, "all_projects": True,
            "include_roots": [], "exclude_roots": [], "non_project_roots": [],
            "recall_personal": True,
        }
        self.value = dict(
            device_home=str(self.home), enabled=True, scope=scope, legacy_projects=[],
            approved_scope_sha256=digest(scope), server_scope_sha256=digest(scope),
        )
        profile, content, release = (self.home / name for name in ("profile", "content", "release"))
        meta = {"release_policy": str(release), "release_policy_sha256": metadata.write(release, {})}
        enrolled = {"runtime": {
            "codex_home": str(self.home / ".codex"),
            "content_cache": str(self.home / "cache"),
            "https_profile": str(profile), "https_profile_sha256": metadata.write(profile, {}),
            "content_policy": str(content), "content_policy_sha256": metadata.write(content, {}),
        }}
        self.enterContext(patch.object(project_memory, "registration", return_value=(meta, enrolled)))
        self.enterContext(patch.object(project_settings, "registration", return_value=(meta, enrolled)))
        self.enterContext(patch.object(collection, "load", return_value=self.value))
        self.enterContext(patch.object(launcher_update, "prepare_native_hook"))
        self.enterContext(patch.object(launcher_update, "native_hook_command", return_value="synthetic-hook"))
        self.enterContext(patch.object(os, "getcwd", return_value=str(self.root)))

    def prepare(self, harness, *, mode="codex-project", install=True, legacy=False):
        path = project_settings.project_settings(self.home, self.root, harness=harness)
        args = SimpleNamespace(
            device_home=str(self.home), project_root=str(self.root), harness=harness,
            output=str(path), query="", server_bundle=None,
        )
        if not path.exists():
            project_memory.setup(args)
        saved = metadata.private_json(path)
        recall = path.with_name("recall.json")
        saved.update(source_mode=mode, recall_policy=str(recall),
                     recall_policy_sha256=metadata.write(recall, {"lifecycle": "until-disabled", "enabled": True}))
        if mode == "codex-project":
            capture = path.with_name("capture.json")
            saved.update(capture_policy=str(capture), capture_policy_sha256=metadata.write(capture, {}))
        if legacy:
            saved.pop("harness")
        pin = metadata.write(path, saved)
        if install:
            project_memory.install(dict(saved, harness=harness), path, pin)
            self.settings[harness] = str(path)
        return saved, {"root": str(self.root), "settings": str(path), "settings_sha256": pin}

    def invoke(self, harness, entry, event):
        payload = dict(cwd=str(self.root), session_id="synthetic-session",
                       turn_id="synthetic-turn", generation_id="synthetic-generation",
                       hook_event_name=event, prompt="Synthetic question", stop_hook_active=False)
        stream = SimpleNamespace(buffer=io.BytesIO(json.dumps(payload).encode()))
        out, err = io.StringIO(), io.StringIO()
        settings = self.settings[harness] if entry == "project" else None
        with (
            patch.object(sys, "stdin", stream),
            patch.object(sys, "stdout", out),
            patch.object(sys, "stderr", err),
        ):
            self.assertEqual(host_binding.run_native_hook(str(self.home), harness, settings), 0)
        self.assertNotIn("review-required", err.getvalue())
        self.assertNotIn("registration unavailable", err.getvalue())
        return json.loads(out.getvalue())

    def assert_route(self, harness, *, capture=None, recall=None):
        with ExitStack() as stack:
            global_prompt = stack.enter_context(patch.object(
                collection if harness == "codex" else events,
                "submit_hook" if harness == "codex" else "capture_messages",
                return_value={"status": "staged"},
            ))
            global_stop = global_prompt if harness == "codex" else stack.enter_context(
                patch.object(events, "finish_assistant", return_value={"status": "staged"})
            )
            global_recall = stack.enter_context(patch.object(
                collection, "recall_prompt", return_value=[{"content": "Synthetic global memory"}]
            ))
            project_capture = stack.enter_context(patch.object(
                project_memory, "capture", return_value={"status": "staged"}
            ))
            project_recall = stack.enter_context(patch.object(
                project_memory, "recalled", return_value=[{"content": "Synthetic project memory"}]
            ))
            stack.enter_context(patch.object(collection, "schedule_delivery"))
            stack.enter_context(patch("agent_brain_client.runtime.delivery.schedule_project"))
            stack.enter_context(patch("agent_brain_client.runtime.delivery.schedule_project_final"))
            stack.enter_context(patch.object(transcript, "observe", return_value="unavailable"))
            stack.enter_context(patch.object(project_memory, "capture_enabled", return_value=True))
            stack.enter_context(patch.object(project_configuration, "normalize", side_effect=lambda _, p: p))
            stack.enter_context(patch.object(project_configuration, "register_completion"))
            stack.enter_context(patch.object(project_configuration, "complete_observation"))
            for entry in ("global", "project") if harness in self.settings else ("global",):
                with self.subTest(harness=harness, entry=entry):
                    self.assertEqual(self.invoke(harness, entry, "SessionStart"), {})
                    output = self.invoke(harness, entry, "UserPromptSubmit")
                    if recall == entry:
                        self.assertIn(f"Synthetic {entry} memory", json.dumps(output))
                    else:
                        self.assertEqual(output, {})
                    self.assertEqual(self.invoke(harness, entry, "Stop"), {})
        global_count = (2 if harness == "codex" else 1) if capture == "global" else 0
        self.assertEqual(global_prompt.call_count, global_count)
        self.assertEqual(global_stop.call_count, global_count)
        self.assertEqual(project_capture.call_count, 2 if capture == "project" else 0)
        self.assertEqual(global_recall.call_count, int(recall == "global"))
        self.assertEqual(project_recall.call_count, int(recall == "project"))

    def test_global_and_project_owners_are_scoped_to_each_host(self):
        for harness in ("codex", "codebuddy"):
            self.assert_route(harness, capture="global", recall="global")
        self.prepare("codex")
        self.assert_route("codex", capture="project", recall="project")
        self.assert_route("codebuddy", capture="global", recall="global")
        self.prepare("codebuddy")
        self.assert_route("codex", capture="project", recall="project")
        self.assert_route("codebuddy", capture="project", recall="project")

    def test_prepared_settings_do_not_delegate_and_installed_read_only_does(self):
        for harness in ("codex", "codebuddy"):
            self.prepare(harness, mode="recall-only", install=False)
            self.assert_route(harness, capture="global", recall="global")
            self.prepare(harness, mode="recall-only")
            self.assert_route(harness, recall="project")

    def test_current_project_stop_and_retained_host_stop_remain_independent(self):
        saved, _ = self.prepare("codex")
        metadata.write(Path(saved["off_file"]), {})
        self.assert_route("codex")
        self.assert_route("codebuddy", capture="global", recall="global")
        project_settings.seed_host_stops(self.home, [
            dict(harness="codebuddy", root=str(self.root), stopped=True, enabled=True),
        ])
        self.assert_route("codebuddy")
        self.prepare("codebuddy")
        self.assert_route("codebuddy")

    def test_old_codex_delegation_and_retired_marker_do_not_affect_codebuddy(self):
        self.value["legacy_projects"] = [{"root": str(self.root)}]
        self.assert_route("codex")
        self.assert_route("codebuddy", capture="global", recall="global")
        saved, reference = self.prepare("codex", legacy=True)
        self.value["legacy_projects"] = [reference]
        self.assert_route("codex", capture="project", recall="project")
        self.assert_route("codebuddy", capture="global", recall="global")
        metadata.write(Path(saved["off_file"]), {})
        reference["capture_delegated"] = False
        self.assert_route("codex", capture="global", recall="global")
        self.assert_route("codebuddy", capture="global", recall="global")
        Path(saved["off_file"]).unlink()
        self.assert_route("codex", capture="project", recall="project")

    def test_original_global_default_recalls_from_ordinary_directory_without_capture(self):
        (self.root / ".git").rmdir()
        for harness in ("codex", "codebuddy"):
            self.assert_route(harness, recall="global")

    def test_unapproved_global_source_does_not_inherit_project_approval(self):
        self.prepare("codebuddy")
        self.value["server_scope_sha256"] = None
        self.assert_route("codebuddy", capture="project", recall="project")
        self.assert_route("codex")
