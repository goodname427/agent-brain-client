from agent_brain_client.adapters.storage import metadata as metadata_io, registration as registration_store
import agent_brain_client.runtime.host_binding as host_binding
import agent_brain_client.adapters.storage.bounded_json as adapters_storage_bounded_json
import agent_brain_client.adapters.harnesses.hook_output as adapters_harnesses_hook_output
import agent_brain_client.application.memory.context as memory_context
import agent_brain_client.adapters.storage.collection as source_policy
import agent_brain_client.adapters.storage.metadata as metadata
"""CodeBuddy host transactions and real Client outbox with synthetic sources."""
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ('src', 'src', 'tests')]
import agent_brain_client.adapters.harnesses.codebuddy.configuration as cbhost
import agent_brain_client.adapters.harnesses.codebuddy.events as cb
import agent_brain_client.adapters.harnesses.codebuddy.transcript as native_transcript
import agent_brain_client.interfaces.cli.codebuddy as entry
import agent_brain_client.runtime.collection as gm
from agent_brain_client.domain.scopes import digest
import test_content_outbox as fixture
from test_event_hook import accepted


class Configuration(unittest.TestCase):
    def test_jsonc_narrow_edit_keeps_comments_urls_and_other_servers(self):
        text = '{\n// user settings\n"permissions":{"allow":["Read"],},\n"mcpServers":{ /* keep */ "other":{"url":"https://example.invalid/a//b"},},\n}\n'
        changed = cbhost.render_json(text, {'command': 'python', 'args': ['a b']}, None)
        self.assertIn('// user settings', changed.decode())
        self.assertIn('/* keep */ "other":{"url":"https://example.invalid/a//b"}', changed.decode())
        self.assertEqual(cbhost.Document(changed.decode()).value['permissions'], {'allow': ['Read']})
        removed = cbhost.render_json(changed.decode(), None, {'command': 'python', 'args': ['a b']}, remove=True)
        self.assertEqual(cbhost.Document(removed.decode()).value, cbhost.Document(text).value)

    def test_invalid_and_duplicate_config_preserved(self):
        for text in ('{"hooks":{},"hooks":{}}', '{"a":NaN}', '{"a":1', '[]', '{/* unclosed'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                cbhost.Document(text)
        with self.assertRaises(ValueError):
            cbhost.render_json('{"mcpServers":{"agent_brain_server":{"command":"user-owned"}}}', {}, None)

    def test_hook_merge_keeps_permission_and_other_hook_semantics(self):
        existing = {'hooks': {'UserPromptSubmit': [{'hooks': [{'type': 'command', 'command': 'user-hook'}]}], 'Stop': [{'hooks': []}]}, 'permissions': {'deny': ['Bash']}}
        wanted = {kind: {'hooks': [{'type': 'command', 'command': 'adapter-hook'}]} for kind in ('UserPromptSubmit', 'SessionStart', 'Stop')}
        first = cbhost.render_json(json.dumps(existing), wanted, None, hooks=True)
        second = cbhost.render_json(first.decode(), wanted, wanted, hooks=True)
        self.assertEqual(first, second)
        result = cbhost.Document(second.decode()).value
        self.assertEqual(result['permissions'], existing['permissions'])
        self.assertEqual(result['hooks']['Stop'][0], existing['hooks']['Stop'][0])
        self.assertEqual(result['hooks']['UserPromptSubmit'][0], existing['hooks']['UserPromptSubmit'][0])
        with self.assertRaises(ValueError):
            cbhost.render_json(first.decode().replace('adapter-hook', 'outside-edit'), wanted, wanted, hooks=True)

    def test_cli_priority_ide_path_and_guidance_ownership(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            native = home / '.codebuddy'
            native.mkdir()
            self.assertEqual(cbhost.mcp_paths(home, 'both'), [native / 'mcp.json', native / '.mcp.json'])
            (native / 'mcp.json').write_text('{}')
            self.assertEqual(cbhost.mcp_paths(home, 'both'), [native / 'mcp.json'])
            (native / '.mcp.json').write_text('{}')
            self.assertEqual(cbhost.mcp_paths(home, 'cli'), [native / '.mcp.json'])
        prior = cbhost.BEGIN + "\nSynthetic prior instructions\n" + cbhost.END
        for newline in ('\n', '\r\n'):
            with self.subTest(newline=newline):
                source = 'Existing personal instruction.  ' + newline * 2
                mapped = cbhost.guidance(source)
                self.assertEqual(mapped, (source + cbhost.GUIDANCE.replace('\n', newline) + newline).encode())
                self.assertEqual(cbhost.guidance(mapped.decode(), previous=True, remove=True),
                                 (source + newline).encode())
                with self.assertRaises(ValueError):
                    cbhost.guidance(mapped.decode())
                self.assertEqual(cbhost.guidance(source + prior.replace('\n', newline), previous=True,
                                                 remove=True, recorded=prior), source.encode())


@unittest.skipUnless(sys.platform in ('darwin', 'win32'), 'Native Client filesystem required')
class Installation(unittest.TestCase):
    # Configuration ownership/rollback needs real pinned files, but no runtime
    # import closure. The frozen-runtime/subprocess/drift tests use all files.
    NARROW_RUNTIME = {
        "test_existing_binding_or_edited_owned_hook_is_not_overwritten",
        "test_ide_rule_migrates_legacy_receipt_and_preserves_user_rules",
        "test_ide_rule_is_automatic_on_creation_and_keeps_user_disabled_header",
        "test_ide_rule_accepts_crlf_and_preserves_body_edits_for_review",
        "test_rule_collision_and_disabled_binding_are_not_overwritten",
        "test_legacy_receipt_owner_repair_requires_the_original_private_journal",
        "test_failure_and_interrupted_transaction_restore_all_images",
        "test_linked_native_config_is_rejected",
    }

    def setUp(self):
        if self._testMethodName in self.NARROW_RUNTIME:
            replacement = patch(
                "agent_brain_client.adapters.packages.layout.PYTHON_FILES",
                ("src/agent_brain_client/interfaces/cli/codebuddy.py",),
            )
            replacement.start()
            self.addCleanup(replacement.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / 'home'
        self.home.mkdir()
        self.native = self.home / '.codebuddy'
        self.native.mkdir()
        self.settings = self.native / 'settings.json'
        self.original = b'{// keep comment\n"permissions":{"deny":["Bash"]},"hooks":{"Stop":[]}}\n'
        self.settings.write_bytes(self.original)
        self.core = SimpleNamespace()
        prepare = patch("agent_brain_client.adapters.installation.launcher_update.prepare_native_hook")
        prepare.start()
        self.addCleanup(prepare.stop)

    def install(self, **kwargs):
        return cbhost.install(self.home, ROOT, self.core, **kwargs)

    def test_install_repeat_uninstall_and_frozen_code_survive_source_checkout(self):
        if os.name == 'nt':
            from test_windows_native import host_security
            host_before=host_security(self.settings)
        result = self.install()
        self.assertTrue(result['installed'])
        for name in ("CODEBUDDY.md", "rules/agent-brain-client.md"):
            self.assertIn(cbhost.HOST_GUIDANCE, (self.native / name).read_text())
        from agent_brain_client.adapters.platforms.filesystem import private_mode
        private_mode(cbhost.state_directory(self.home)/'registration.json',owner=True)
        if os.name == 'nt':
            self.assertEqual(host_security(self.settings),host_before)
        self.assertEqual(result['model_loaded'], 'unknown')
        settings = cbhost.Document(self.settings.read_text()).value
        self.assertEqual(settings['permissions'], {'deny': ['Bash']})
        self.assertEqual(len(settings['hooks']['Stop']), 1)
        self.assertIn('// keep comment', self.settings.read_text())
        after = self.settings.read_bytes()
        self.install()
        self.assertEqual(after, self.settings.read_bytes())
        receipt = adapters_storage_bounded_json.read_json(cbhost.state_directory(self.home) / 'registration.json')
        command = receipt['mcp']
        entry_path = Path(command['args'][command['args'].index('-B') + 1])
        self.assertNotIn(str(ROOT), str(entry_path))
        self.assertEqual(entry_path.read_bytes(), (ROOT / 'src/agent_brain_client/interfaces/cli/codebuddy.py').read_bytes())
        isolated = subprocess.run([command['command'], *command['args']], cwd=self.home, capture_output=True, timeout=15)
        self.assertEqual(isolated.returncode, 2)
        self.assertEqual(json.loads(isolated.stderr)['status'], 'codebuddy-review-or-resume-required')
        self.assertEqual(isolated.stdout, b'')
        self.assertNotIn(b'ModuleNotFoundError', isolated.stderr)
        self.assertTrue(self.install(remove=True)['backend_preserved'])
        settings = cbhost.Document(self.settings.read_text()).value
        self.assertEqual(settings['permissions'], {'deny': ['Bash']})
        self.assertEqual(settings['hooks']['UserPromptSubmit'], [])
        self.assertNotIn('agent_brain_server', (self.native / '.mcp.json').read_text())
        self.assertFalse((self.home / '.codex').exists())
        self.install()

    def test_shared_runtime_drift_requires_binding_refresh_before_loading_core(self):
        from agent_brain_client.adapters.packages.layout import source_python_members
        from agent_brain_client.adapters.platforms.filesystem import private_directory
        from agent_brain_client.adapters.harnesses.codex.collection_installation import freeze_code
        PYTHON_FILES = source_python_members(ROOT)
        directory = private_directory(source_policy.settings_path(self.home).parent)
        pins = {name: metadata.digest((ROOT / name).read_bytes()) for name in PYTHON_FILES}
        freeze_code(directory, pins)
        metadata.write(directory / 'settings.json', {'device_home':str(self.home), 'code_sha256':pins})
        self.assertIs(host_binding.load_core(self.home), gm)
        changed = dict(pins)
        name = 'src/agent_brain_client/runtime/collection.py'
        raw = (ROOT / name).read_bytes() + b'\n# Synthetic different reviewed runtime\n'
        changed[name] = metadata.digest(raw)
        root = private_directory(directory / 'code' / metadata.digest(json.dumps(changed, sort_keys=True).encode()))
        for file in PYTHON_FILES:
            target = root / file
            private_directory(target.parent)
            target.write_bytes(raw if file == name else (ROOT / file).read_bytes())
            target.chmod(0o600)
        metadata.write(root / 'code.json', {"schema": 1, "files": changed})
        metadata.write(directory / 'settings.json', {'device_home':str(self.home), 'code_sha256':changed})
        with self.assertRaisesRegex(ValueError, 'Refresh the Harness binding'):
            host_binding.load_core(self.home)

    def test_existing_binding_or_edited_owned_hook_is_not_overwritten(self):
        config = self.native / 'mcp.json'
        config.write_text('{"mcpServers":{"agent_brain_server":{"command":"other"}}}')
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.settings.read_bytes(), self.original)
        config.unlink()
        self.install()
        original = self.settings.read_text()
        text = cbhost.Document(original).patch(('hooks', 'Stop', 0, 'hooks', 0, 'command'),
                                               'synthetic-outside-edit')
        self.assertNotEqual(text, original)
        self.settings.write_text(text)
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.settings.read_text(), text)

    def test_ide_rule_migrates_legacy_receipt_and_preserves_user_rules(self):
        legacy = self.native / 'CODEBUDDY.md'
        legacy.write_text("Personal instruction\n")
        prior = cbhost.BEGIN + "\nSynthetic prior instructions\n" + cbhost.END
        with patch.object(cbhost, "instruction_paths", return_value=[legacy]), patch.object(cbhost, "GUIDANCE", prior):
            self.install(surface='ide')
        rule = self.native / 'rules/agent-brain-client.md'
        self.assertIn(prior, legacy.read_text())
        self.assertFalse(rule.exists())
        user_rule = self.native / 'rules/agent-brain.md'
        user_rule.parent.mkdir()
        user_rule.write_text('---\nenabled: false\n---\nKeep my personal rule unchanged.\n')
        receipt_file = cbhost.state_directory(self.home) / 'registration.json'
        receipt = metadata.private_json(receipt_file)
        receipt.pop('instruction_paths')
        metadata.write(receipt_file, receipt)
        self.assertTrue(cbhost.refresh(self.home, ROOT, check_only=True)['update_available'])
        self.assertFalse(rule.exists())
        self.assertTrue(cbhost.refresh(self.home, ROOT)['native_changed'])
        self.assertIn(cbhost.GUIDANCE, rule.read_text())
        self.assertTrue(rule.read_text().startswith(cbhost.IDE_HEADER))
        self.assertNotIn(cbhost.BEGIN, legacy.read_text())
        self.assertIn('Personal instruction', legacy.read_text())
        self.assertEqual(user_rule.read_text(), '---\nenabled: false\n---\nKeep my personal rule unchanged.\n')
        self.install(surface='ide', remove=True)
        self.assertNotIn(cbhost.BEGIN, rule.read_text())
        self.assertEqual(user_rule.read_text(), '---\nenabled: false\n---\nKeep my personal rule unchanged.\n')

    def test_ide_rule_is_automatic_on_creation_and_keeps_user_disabled_header(self):
        prior = cbhost.BEGIN + "\nSynthetic prior instructions\n" + cbhost.END
        with patch.object(cbhost, "GUIDANCE", prior):
            self.install(surface='both')
        rule = self.native / 'rules/agent-brain-client.md'
        cli = self.native / 'CODEBUDDY.md'
        self.assertTrue(rule.read_text().startswith('---\nalwaysApply: true\nenabled: true\n---\n'))
        self.assertFalse(cli.read_text().startswith('---'))
        original_rule = rule.read_bytes()
        disabled_rule = original_rule.replace(b'enabled: true', b'enabled: false').replace(
            b'alwaysApply: true', b'alwaysApply: false\ndescription: User controlled')
        user_prefix, user_suffix = b"Personal guidance.  \r\n\r\n", b"\r\nPersonal note.  \r\n"
        before = {
            rule: disabled_rule,
            cli: user_prefix + prior.encode().replace(b"\n", b"\r\n") + user_suffix,
        }
        for path, data in before.items():
            path.write_bytes(data)
        self.assertTrue(cbhost.refresh(self.home, ROOT, check_only=True)['update_available'])
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)
        refreshed = cbhost.refresh(self.home, ROOT)
        self.assertEqual(refreshed['native_changes'], {'mcp': False, 'hooks': False, 'guidance': True})
        self.assertEqual(rule.read_bytes(), disabled_rule.replace(prior.encode(), cbhost.GUIDANCE.encode()))
        self.assertEqual(cli.read_bytes(), user_prefix + cbhost.GUIDANCE.encode().replace(b"\n", b"\r\n") + user_suffix)
        self.assertFalse(cbhost.refresh(self.home, ROOT, check_only=True)['update_available'])
        self.assertFalse(cbhost.refresh(self.home, ROOT)['native_changed'])
        self.install(remove=True)
        self.assertEqual(cli.read_bytes(), user_prefix + user_suffix)
        self.assertIn('enabled: false', rule.read_text())
        self.assertIn('alwaysApply: false', rule.read_text())
        self.assertNotIn(cbhost.BEGIN, rule.read_text())

    def test_ide_rule_accepts_crlf_and_preserves_body_edits_for_review(self):
        self.install(surface='ide')
        rule = self.native / 'rules/agent-brain-client.md'
        crlf = rule.read_bytes().replace(b'\n', b'\r\n')
        rule.write_bytes(crlf)
        self.assertFalse(cbhost.refresh(self.home, ROOT, check_only=True)['update_available'])
        self.assertFalse(cbhost.refresh(self.home, ROOT)['native_changed'])
        self.assertEqual(rule.read_bytes(), crlf)
        changed = crlf.replace(b"authorized shared memory", b"Synthetic edited content")
        self.assertNotEqual(changed, crlf)
        rule.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, 'instruction block preserved'):
            cbhost.refresh(self.home, ROOT)
        self.assertEqual(rule.read_bytes(), changed)
        rule.write_bytes(crlf)
        self.install(remove=True)
        self.assertEqual(rule.read_bytes(), b"")

    def test_upgrade_refreshes_existing_surface_without_installing_absent_hosts(self):
        from agent_brain_client.adapters.installation import updates
        from agent_brain_client.adapters.packages.layout import PYTHON_FILES
        from agent_brain_client.runtime.host_maintenance import HostMaintenance
        adapter = updates.RegisteredClientInstallation(self.home, setup_sources=lambda: {}, host_hooks=HostMaintenance(self.home))
        active = {"package": str(ROOT), "version": "0.8.5", "commit": "c" * 40}
        adapter.channel = SimpleNamespace(verified_active=lambda: active)
        def shared_refresh(**kwargs):
            return {'status': 'global-hook-current', 'native_changed': False,
                    'update_available': False}
        with patch("agent_brain_client.runtime.host_maintenance.registered_hosts", side_effect=lambda home: ["codebuddy"] if (cbhost.state_directory(home) / "registration.json").exists() and not metadata.private_json(cbhost.state_directory(home) / "registration.json").get("removed") else []):
            adapter.refresh_hooks()
            self.assertFalse((cbhost.state_directory(self.home) / 'registration.json').exists())
            self.install(surface='cli')
            old = (self.native / '.mcp.json').read_bytes()
            source = self.home / 'synthetic-source'
            from agent_brain_client.adapters.packages.layout import source_python_members
            for name in source_python_members(ROOT):
                target = source / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            stub = source / "src/agent_brain_client/adapters/installation/launcher_update.py"
            stub.write_bytes(stub.read_bytes() + b"\ndef prepare_native_hook(home): pass\n")
            (source / "dev/build").mkdir(parents=True)
            (source / "dev/build/package.py").touch()
            changed = source / 'src/agent_brain_client/runtime/collection.py'
            changed.write_bytes(changed.read_bytes() + b'\n# synthetic upgrade\n')
            active["package"] = str(source)
            with patch("agent_brain_client.runtime.host_maintenance.ROOT", source):
                checked = adapter.refresh_hooks(check_only=True)
                self.assertTrue(checked['update_available'])
                self.assertEqual((self.native / '.mcp.json').read_bytes(), old)
                updated = adapter.refresh_hooks()
                self.assertTrue(updated['native_changed'])
                self.assertTrue(updated['mcp_registration_changed'])
                self.assertFalse(updated['hook_configuration_changed'])
                self.assertNotEqual((self.native / '.mcp.json').read_bytes(), old)
                self.assertFalse((self.native / 'mcp.json').exists())
                self.assertFalse((self.native / 'rules/agent-brain-client.md').exists())
                receipt = metadata.private_json(cbhost.state_directory(self.home) / 'registration.json')
                frozen = Path(receipt['mcp']['args'][4]).parents[4]
                self.assertEqual((frozen / 'src/agent_brain_client/runtime/collection.py').read_bytes(), changed.read_bytes())
                self.assertFalse(adapter.refresh_hooks()['native_changed'])
            self.install(surface='cli', remove=True)
            self.assertFalse(adapter.refresh_hooks()['native_changed'])
            self.assertNotIn(cbhost.NAME, (self.native / '.mcp.json').read_text())

    def test_public_entry_keeps_the_registered_surface_and_updates_once(self):
        from contextlib import redirect_stdout
        from agent_brain_client.interfaces.cli import install as installer
        from agent_brain_client.runtime import installation, updates

        def invoke(*args):
            output = io.StringIO()
            with redirect_stdout(output):
                code = installer.main(["--harness", "codebuddy", *args])
            return code, json.loads(output.getvalue())

        with (
            patch.object(Path, "home", return_value=self.home),
            patch.object(installation, "resolve_connection", return_value=({"endpoint": "https://synthetic.invalid"}, "a" * 64)),
            patch.object(installation, "run", return_value={
                "status": "content-native-client-installed", "installed": True,
                "update_check_performed": False,
            }),
            patch.object(installation, "finish_install", side_effect=AssertionError("Existing shared setup must be preserved")),
            patch.object(updates, "reexec_update_runtime", return_value=None),
            patch.object(host_binding, "inspect_backend", return_value=(None, {"status": "verified", "installed": True})),
            patch.object(source_policy, "load", return_value={}),
            patch.object(source_policy, "approved", return_value=True),
            patch.object(entry, "probe", side_effect=AssertionError("Existing binding needs no second probe")),
            patch.object(entry, "binding_source", side_effect=AssertionError("Existing binding needs no new snapshot")),
        ):
            settings = source_policy.settings_path(self.home)
            settings.parent.mkdir(parents=True)
            settings.touch()
            receipt = cbhost.state_directory(self.home) / "registration.json"
            for surface in ("ide", "cli", "both"):
                with self.subTest(surface=surface):
                    self.install(surface=surface)
                    original = receipt.read_bytes()
                    code, installed = invoke("--action", "install")
                    self.assertEqual(code, 0, installed)
                    self.assertEqual(installed["installation_stages"]["native_mcp"]["surface"], surface)
                    self.assertFalse(installed["native_changed"])
                    self.assertEqual(receipt.read_bytes(), original)

                    def apply_update(home, action):
                        refreshed = cbhost.refresh(home, ROOT)
                        return {"status": "client-update-updated", "channel_checked": True, "global_hook": refreshed}

                    with (
                        patch.object(cbhost, "registered_stdio", return_value={
                            "type": "stdio", "command": "/synthetic/fixed-launcher", "args": [],
                        }),
                        patch.object(updates, "manage_update", side_effect=apply_update) as update,
                        patch.object(entry, "configure_binding", side_effect=AssertionError("Update must not rebind")),
                    ):
                        code, updated = invoke("--action", "update")
                        self.assertEqual(code, 0, updated)
                        update.assert_called_once_with(self.home, "update")
                        self.assertEqual(updated["global_hook"]["surface"], surface)
                        self.assertEqual(metadata.private_json(receipt)["surface"], surface)
                        updated_receipt = receipt.read_bytes()
                        code, repeated = invoke("--action", "update")
                        self.assertEqual(code, 0, repeated)
                        self.assertFalse(repeated["global_hook"]["native_changed"])
                        self.assertEqual(receipt.read_bytes(), updated_receipt)
                    code, removed = invoke("--action", "unbind")
                    self.assertEqual(code, 0, removed)
                    self.assertEqual(removed["status"], "host-unbound")
                    self.assertTrue(metadata.private_json(receipt)["removed"])
                    self.assertTrue(settings.exists())

    def test_fresh_installation_removes_only_registered_instruction_blocks(self):
        self.install(surface='both')
        rule = self.native / 'rules/agent-brain-client.md'
        legacy = self.native / 'CODEBUDDY.md'
        user_rule = self.native / 'rules/personal.md'
        user_rule.write_text('Personal instruction remains.\n')
        payload = cbhost.fresh_installation_payload(self.home)
        self.assertNotIn(cbhost.BEGIN.encode(), payload[rule])
        self.assertEqual(payload[rule], b"")
        self.assertNotIn(cbhost.BEGIN.encode(), payload[legacy])
        self.assertNotIn(user_rule, payload)
        self.assertIn(cbhost.BEGIN, rule.read_text())

    def test_rule_collision_and_disabled_binding_are_not_overwritten(self):
        rules = self.native / 'rules'
        rules.mkdir()
        rule = rules / 'agent-brain-client.md'
        rule.write_text(cbhost.GUIDANCE + '\n')
        with self.assertRaises(ValueError):
            self.install(surface='ide')
        self.assertEqual(self.settings.read_bytes(), self.original)
        rule.unlink()
        self.install(surface='ide')
        config = self.native / 'mcp.json'
        disabled = cbhost.Document(config.read_text()).patch(('mcpServers', cbhost.NAME, 'disabled'), True)
        config.write_text(disabled)
        self.assertFalse(cbhost.refresh(self.home, ROOT)['native_changes']['mcp'])
        self.assertEqual(config.read_text(), disabled)
        with self.assertRaises(ValueError):
            self.install(surface='ide')
        with self.assertRaises(ValueError):
            self.install(surface='ide', remove=True)
        self.assertEqual(config.read_text(), disabled)

    def test_legacy_receipt_owner_repair_requires_the_original_private_journal(self):
        self.install()
        directory = cbhost.state_directory(self.home)
        file, journal = directory / 'registration.json', directory / 'transaction.json'
        record = metadata.private_json(journal)
        record['host'][str(file)].pop('private')
        metadata.write(journal, record)
        before = file.read_bytes()
        settings = self.settings.read_bytes()
        actual = metadata.private_json
        failed = []
        def inherited_owner(path, *args, **kwargs):
            if Path(path) == file and not failed:
                failed.append(True)
                raise ValueError('Owned private Windows item required')
            return actual(path, *args, **kwargs)
        with patch.object(cbhost, 'os', SimpleNamespace(name='nt')), \
                patch.object(metadata_io, 'private_json', side_effect=inherited_owner):
            self.assertEqual(cbhost.registration(file, journal, self.core), json.loads(before))
        self.assertEqual(file.read_bytes(), before)
        self.assertEqual(self.settings.read_bytes(), settings)
        from agent_brain_client.adapters.platforms.filesystem import private_mode
        private_mode(file, owner=True)
        # A changed receipt cannot use the old owner failure to overwrite data.
        file.write_bytes(before + b' ')
        failed.clear()
        with patch.object(cbhost, 'os', SimpleNamespace(name='nt')), \
                patch.object(metadata_io, 'private_json', side_effect=inherited_owner), \
                patch('agent_brain_client.adapters.storage.host_files.host_atomic') as write:
            with self.assertRaises(ValueError):
                cbhost.registration(file, journal, self.core)
            write.assert_not_called()
        self.assertEqual(file.read_bytes(), before + b' ')

    def test_failure_and_interrupted_transaction_restore_all_images(self):
        from agent_brain_client.adapters.storage.host_files import host_apply as real_apply
        def interrupted(rows, persist):
            real_apply(rows, persist)
            raise OSError('Synthetic post-write failure')
        with patch('agent_brain_client.adapters.storage.host_files.host_apply', side_effect=interrupted), self.assertRaises(OSError):
            self.install()
        self.assertEqual(self.settings.read_bytes(), self.original)
        self.assertFalse((self.native / '.mcp.json').exists())
        self.assertFalse((cbhost.state_directory(self.home) / 'registration.json').exists())
        with patch('agent_brain_client.adapters.storage.host_files.host_apply', side_effect=lambda rows, persist: (real_apply(rows, persist), (_ for _ in ()).throw(SystemExit(7)))):
            with self.assertRaises(SystemExit):
                self.install()
        cbhost.recover(self.home, self.core)
        self.assertEqual(self.settings.read_bytes(), self.original)
        self.assertFalse((cbhost.state_directory(self.home) / 'registration.json').exists())
        self.install()

    def test_linked_native_config_is_rejected(self):
        other = self.home / 'user.json'
        other.write_text('{}')
        try:
            (self.native / 'mcp.json').symlink_to(other)
        except OSError:
            self.skipTest('Symlink creation unavailable for this account')
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(other.read_text(), '{}')


@unittest.skipUnless(sys.platform in ('darwin', 'win32'), 'Native Client filesystem required')
class Hooks(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture.Outbox('test_same_id_cannot_change_request_or_cas_base')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.queue = self.fixture.adapter
        root = str(self.fixture.home)
        self.local = {'kind': 'project', 'cwd': root, 'project_root': root, 'repository_root': root}
        scope = {'schema': 1, 'profile_id': 'a' * 32, 'all_projects': True, 'include_roots': [], 'exclude_roots': [], 'non_project_roots': [], 'recall_personal': True}
        self.value = {'device_home': root, 'enabled': True, 'scope': scope, 'approved_scope_sha256': digest(scope), 'server_scope_sha256': digest(scope)}
        self.client = SimpleNamespace(actor='synthetic-owner', status=lambda session: {'source_admitted': True})
        self.sent = []
        self.staged = []
        enqueue = self.queue._enqueue
        def stage(request, *args, **kwargs):
            result = enqueue(request, *args, **kwargs)
            if not any(row['request_id'] == request['request_id'] for row in self.staged):
                self.staged.append(copy.deepcopy(request))
            return result
        staged = patch.object(self.queue, '_enqueue', side_effect=stage)
        staged.start()
        self.addCleanup(staged.stop)
        def send(request):
            self.sent.append(copy.deepcopy(request))
            return accepted(request)
        self.fixture.cloud.request = send
        self.core = SimpleNamespace(approved=source_policy.approved, load=lambda home: self.value,
                                    adapter=lambda value, local: (self.client, self.queue),
                                    eligible=lambda value, cwd, **kwargs: self.local, recall_prompt=Mock(return_value=[{'content': 'Synthetic recalled memory'}]), schedule_delivery=Mock(), hook_context=adapters_harnesses_hook_output.hook_context)
        from agent_brain_client.runtime.collection import global_hook_route
        self.core.global_hook_route = global_hook_route
        queue = patch.object(cb, 'open_queue', return_value=(self.client, self.queue))
        queue.start()
        self.addCleanup(queue.stop)
        self.payload = {'hook_event_name': 'UserPromptSubmit', 'session_id': 'native-session', 'generation_id': 'generation-1',
                        'cwd': root, 'prompt': 'Synthetic user prefers Python', 'transcript_path': '/must-not-be-read/synthetic.jsonl'}

    def hook(self, **changes):
        result = cb.hook(self.fixture.home, io.BytesIO(json.dumps(dict(self.payload, **changes)).encode()), core=self.core)
        self.assertEqual(self.sent, [], 'Foreground Hook must not send queued observations')
        return result

    def test_prompt_capture_real_outbox_deduplicates_and_recalls(self):
        output, state = self.hook()
        self.assertEqual(state['local_queue']['state'], 'pending')
        self.assertEqual(len(self.staged), 1)
        self.assertEqual(self.staged[0]['params']['event']['messages'], [{'role': 'user', 'content': self.payload['prompt']}])
        self.assertTrue(self.staged[0]['params']['event']['session_id'].startswith('codebuddy-'))
        self.assertIn('Synthetic recalled memory', output['hookSpecificOutput']['additionalContext'])
        self.hook()
        self.assertEqual(len(self.staged), 1)
        self.hook(generation_id='generation-2')
        self.assertEqual(len(self.staged), 2)
        data = '\n'.join(p.read_text() for p in (self.queue.cache / 'outbox').glob('*.json'))
        self.assertNotIn('transcript_path', data)
        self.assertNotIn('/must-not-be-read', data)
        self.assertFalse(state['data_transferred'])
        self.assertTrue(state['local_queue']['saved'])

    def test_session_start_only_schedules_without_recall_or_replaying_pending(self):
        self.hook()
        queued = [path.read_bytes() for path in (self.queue.cache / 'outbox').glob('*.json')]
        self.core.recall_prompt.reset_mock()
        self.core.schedule_delivery.reset_mock()
        output, state = self.hook(hook_event_name='SessionStart')
        self.assertEqual(output, {})
        self.assertEqual(state['status'], 'session-ready')
        self.core.recall_prompt.assert_not_called()
        self.core.schedule_delivery.assert_called_once()
        self.assertEqual([path.read_bytes() for path in (self.queue.cache / 'outbox').glob('*.json')], queued)

    def test_prompt_does_not_enter_upload_transport_before_recall(self):
        def recall(value, local, payload, query, *, harness):
            self.assertEqual(harness, "codebuddy")
            self.assertEqual(len(self.staged), 1)
            self.assertEqual(self.sent, [])
            self.assertEqual(query, self.payload['prompt'])
            return [{'content': 'Synthetic recalled memory'}]
        self.core.recall_prompt.side_effect = recall
        with patch.object(self.fixture.cloud, 'request', side_effect=AssertionError('Slow upload must not enter foreground')) as transport:
            output, state = self.hook()
        transport.assert_not_called()
        self.assertIn('Synthetic recalled memory', output['hookSpecificOutput']['additionalContext'])
        self.assertEqual(state['local_queue']['state'], 'pending')
        self.assertFalse(state['data_transferred'])

    def test_no_generation_does_not_deduplicate_identical_real_prompts(self):
        self.payload.pop('generation_id')
        self.hook()
        self.hook()
        self.assertEqual(len(self.staged), 2)

    def test_offline_queue_retries_exact_payload_on_redelivery(self):
        with patch.object(self.fixture.cloud, 'request', side_effect=OSError('offline')):
            output, state = self.hook()
        self.assertEqual(state['local_queue']['state'], 'pending')
        pending = next((self.queue.cache / 'outbox').glob('*.json')).read_bytes()
        self.assertTrue(output)
        self.hook()
        self.assertEqual(self.staged[0], json.loads(pending)['request'])
        self.assertEqual(next((self.queue.cache / 'outbox').glob('*.json')).read_bytes(), pending)
        from agent_brain_client.application.queue.delivery import deliver_pending
        deliver_pending(self.queue, allowed=lambda session: True)
        self.assertEqual(self.sent, [json.loads(pending)['request']])

    def test_stop_gate_explicit_private_payload_and_capture_failure_keep_recall_independent(self):
        self.value['enabled'] = False
        stream = Mock()
        stream.read.side_effect = AssertionError('Disabled source cannot consume a prompt')
        output, state = cb.hook(self.fixture.home, stream, core=self.core)
        self.assertEqual(state['status'], 'source-approval-required')
        self.value['enabled'] = True
        output, state = self.hook(prompt='LocalOnly: synthetic private content')
        self.assertEqual(output, {})
        self.assertEqual(state['status'], 'staged')
        self.core.recall_prompt.assert_not_called()
        self.assertEqual(self.staged[0]['params']['event']['messages'],
                         [{'role': 'user', 'content': 'LocalOnly: synthetic private content'}])
        with patch.object(cb, 'capture_messages', side_effect=PermissionError('SECRET')):
            output, state = self.hook()
        self.assertTrue(output)
        self.assertEqual(state['status'], 'capture-unconfirmed')
        self.assertNotIn('SECRET', json.dumps(state))

    def test_pending_events_only_deliver_in_background_with_original_payload(self):
        with patch.object(self.fixture.cloud, 'request', side_effect=OSError('offline')):
            _, state = self.hook()
        self.assertEqual(state['local_queue']['state'], 'pending')
        row = json.loads(next((self.queue.cache / 'outbox').glob('*.json')).read_bytes())
        self.hook(hook_event_name='SessionStart')
        self.assertEqual(self.staged, [row['request']])
        self.assertEqual(self.sent, [])
        self.core.schedule_delivery.assert_called()
        from agent_brain_client.application.queue.delivery import deliver_pending
        deliver_pending(self.queue, allowed=lambda session: True)
        self.assertEqual(self.sent, [row['request']])

    def test_long_unicode_text_is_queued_before_network_and_not_truncated(self):
        text = '合成文字🙂' * 18000
        with patch.object(self.fixture.cloud, 'request', side_effect=AssertionError('Foreground must not upload')):
            result = cb.capture_messages(self.core, self.value, self.local, self.payload,
                                         [{'role': 'assistant', 'content': text}], 'assistant')
        self.assertEqual(result['local_queue']['state'], 'pending')
        self.assertEqual(self.sent, [])
        self.assertGreater(result['native_event_batches'], 1)
        self.assertEqual(''.join(m['content'] for r in self.staged for m in r['params']['event']['messages']), text)
        for request in self.staged:
            self.assertLessEqual(len(json.dumps(request, ensure_ascii=False).encode()), 120000)

    def test_no_stop_transcript_reader_and_generation_drift_is_rejected(self):
        self.hook()
        with self.assertRaises(ValueError):
            cb.capture_messages(self.core, self.value, self.local, self.payload, [{'role': 'user', 'content': 'Changed native generation'}], 'prompt')
        with self.assertRaises(ValueError):
            self.hook(hook_event_name='Stop', stop_hook_active=False)
        self.assertEqual(len(self.staged), 1)


class Protocol(unittest.TestCase):
    def test_capture_queue_uses_shared_core_and_separate_host_binding(self):
        from agent_brain_client.application.queue.outbox import DurableOutbox
        source = fixture.Outbox('test_same_id_cannot_change_request_or_cas_base')
        source.setUp()
        self.addCleanup(source.doCleanups)
        file = source.home / 'content-policy.json'
        metadata.write(file, fixture.POLICY)
        source.cloud.queue_identity = {'transport': 'synthetic-shared-https'}
        core = SimpleNamespace(CollectionClient=lambda value, local: source.cloud)
        registered = {'runtime': {'content_policy': str(file), 'content_policy_sha256': adapters_storage_bounded_json.digest(file.read_bytes()), 'codex_home': str(source.home / '.codex')}}
        local = {'kind': 'non-project', 'cwd': str(source.home), 'project_root': None, 'repository_root': None}
        with patch.object(registration_store, 'registration', return_value=({}, registered)):
            from agent_brain_client.runtime.capture_queues import open_queue
            client, queue = open_queue({'device_home': str(source.home)}, local, 'codebuddy', services=core)
        self.assertIsInstance(queue, DurableOutbox)
        self.assertEqual(client.queue_identity['host_adapter'], 'codebuddy')
        self.assertIn('codebuddy/outboxes', queue.cache.as_posix())
        self.assertNotEqual(queue.queue_sha, source.adapter.queue_sha)
        self.assertFalse((source.home / '.codex').exists())

    def test_gateway_preserves_backend_argv_and_environment(self):
        command = {'command': '/synthetic/python', 'args': ['-I', '/synthetic/startup.py'], 'env': {'SYNTHETIC_CLIENT': '1'}}
        execute = Mock()
        with patch.object(host_binding, 'backend', return_value=(command, {})), patch.object(host_binding.sys, 'platform', 'darwin'):
            host_binding.execute_mcp('/synthetic/home', object(), execute)
        self.assertEqual(execute.call_args.args[:2], ('/synthetic/python', ['/synthetic/python', '-I', '/synthetic/startup.py', '--harness', 'codebuddy']))
        self.assertEqual(execute.call_args.args[2]['SYNTHETIC_CLIENT'], '1')

    def test_probe_requires_authenticated_protocol_result(self):
        command = {'command': '/synthetic/python', 'args': ['-I', '/synthetic/startup.py']}
        with patch.object(host_binding, 'backend', return_value=(command, {})):
            for response in ({'installed': True}, {'protocol_checked': True}, {'protocol_checked': True, 'authentication_checked': True}):
                runner = Mock(return_value=SimpleNamespace(returncode=0, stdout=json.dumps(response).encode()))
                if response.get('authentication_checked'):
                    self.assertTrue(entry.probe('/synthetic/home', object(), runner)['protocol_checked'])
                else:
                    with self.assertRaises(ValueError):
                        entry.probe('/synthetic/home', object(), runner)

    def test_fresh_install_uses_shared_backend_without_codex_home(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            self.assertEqual(registration_store.registry_home(home), home / '.config/agent-brain-client/shared-native')
            state = home / '.config/agent-brain-client'
            from agent_brain_client.adapters.platforms.filesystem import private_directory
            private_directory(state)
            policy = state / 'policy.json'
            native = home / 'original-native'
            metadata.write(policy, {'runtime': {'codex_home': str(native)}})
            metadata.write(state / 'codex-mcp.json', {'release_policy': str(policy), 'release_policy_sha256': adapters_storage_bounded_json.digest(policy.read_bytes())})
            self.assertEqual(registration_store.registry_home(home), native)
            self.assertFalse((home / '.codex').exists())

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac first-install fixture')
    def test_fresh_shared_install_transaction_and_codebuddy_binding(self):
        import test_mac_first_install as first
        fixture = first.FirstInstall('test_first_install_prepared_environment_and_exact_native_transaction')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.fixture()
        fixture.native = fixture.home / '.config/agent-brain-client/shared-native'
        fixture.native.mkdir()
        fixture.config = fixture.native / 'config.toml'
        result = fixture.run_wizard()
        self.assertTrue(result['installed'], result)
        metadata = adapters_storage_bounded_json.read_json(fixture.home / '.config/agent-brain-client/codex-mcp.json')
        policy = adapters_storage_bounded_json.read_json(metadata['release_policy'])
        self.assertEqual(policy['runtime']['codex_home'], str(fixture.native))
        self.assertFalse((fixture.home / '.codex').exists())
        with patch("agent_brain_client.adapters.installation.launcher_update.prepare_native_hook"):
            bound = cbhost.install(fixture.home, ROOT, SimpleNamespace())
        self.assertTrue(bound['installed'])
        self.assertTrue((fixture.home / '.codebuddy/mcp.json').exists())
        self.assertFalse((fixture.home / '.codex').exists())


@unittest.skipUnless(sys.platform in ('darwin', 'win32'), 'Native Client filesystem required')
class Transcript(Hooks):
    def test_cli_direct_stop_text_uses_observed_turn_without_history_read(self):
        self.hook()
        output, result = self.hook(hook_event_name='Stop', stop_hook_active=False,
                                   last_assistant_message='Actual CLI final reply')
        self.assertEqual(output, {})
        self.assertEqual(result['local_queue']['state'], 'pending')
        self.assertEqual(self.staged[-1]['params']['event']['messages'][0]['content'], 'Actual CLI final reply')

    def native_file(self, suffix='.jsonl'):
        directory = self.fixture.home / '.codebuddy/projects/synthetic'
        directory.mkdir(parents=True, exist_ok=True)
        if suffix == '.jsonl':
            path = directory / (self.payload['session_id'] + suffix)
        else:
            directory = directory / self.payload['session_id']
            directory.mkdir()
            path = directory / 'index.json'
        self.payload['transcript_path'] = str(path)
        return path

    def stop(self):
        return self.hook(hook_event_name='Stop', stop_hook_active=False)

    def test_cli_only_reads_future_suffix_and_captures_assistant_text(self):
        path = self.native_file()
        historical = json.dumps({'type': 'assistant', 'message': {'role': 'assistant', 'content': 'Historical text must never transfer'}}) + '\n'
        path.write_text(historical)
        self.hook()
        with path.open('a') as stream:
            stream.write(json.dumps({'type': 'assistant', 'sessionId': self.payload['session_id'], 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'Synthetic final reply'}, {'type': 'thinking', 'thinking': 'Never collect reasoning'}, {'type': 'tool_use', 'input': 'Never collect tools'}]}}) + '\n')
        _, result = self.stop()
        self.assertEqual(result['local_queue']['state'], 'pending')
        self.assertEqual(self.staged[-1]['params']['event']['messages'], [{'role': 'assistant', 'content': 'Synthetic final reply'}])
        self.assertNotIn('Historical text', json.dumps(self.staged))
        self.assertNotIn('Never collect', json.dumps(self.staged))
        self.stop()
        self.assertEqual(len(self.staged), 2)

    def test_ide_reads_only_exact_generation_message_files(self):
        path = self.native_file('.json')
        index = {'messages': [{'id': 'old-assistant', 'role': 'assistant'}, {'id': 'current-assistant', 'role': 'assistant'}],
                 'requests': [{'id': 'old-generation', 'messages': ['old-assistant']}, {'id': 'generation-1', 'messages': ['current-assistant']}]}
        path.write_text(json.dumps(index))
        messages = path.parent / 'messages'
        messages.mkdir()
        # The old referenced message is intentionally absent: no attempt may
        # be made to read it while collecting this generation.
        (messages / 'current-assistant.json').write_text(json.dumps({'id': 'current-assistant', 'role': 'assistant', 'message': json.dumps({'role': 'assistant', 'content': [{'type': 'text', 'text': 'IDE actual final answer'}]})}))
        self.hook()
        index['requests'][1]['state'] = 'complete'
        path.write_text(json.dumps(index))
        _, result = self.stop()
        self.assertEqual(result['local_queue']['state'], 'pending')
        self.assertEqual(self.staged[-1]['params']['event']['messages'][0]['content'], 'IDE actual final answer')

    def test_modern_ide_paths_preserve_exact_session_and_generation(self):
        for base in ('AppData/Local', 'Library/Application Support'):
            for uid in ('', 'synthetic-uid'):
                path = (self.fixture.home / base / 'CodeBuddyExtension/Data'
                        / 'synthetic-user' / 'CodeBuddyIDE' / uid / 'history'
                        / ('a' * 32) / self.payload['session_id'] / 'index.json')
                payload = dict(self.payload, transcript_path=str(path))
                self.assertEqual(native_transcript.native_path(self.fixture.home, payload), path)
                for changed in (dict(payload, session_id='different'),
                                dict(payload, generation_id=None),
                                dict(payload, transcript_path=str(path).replace('history', 'logs')),
                                dict(payload, transcript_path=str(path).replace('a' * 32, 'not-a-workspace-hash'))):
                    with self.subTest(payload=changed), self.assertRaises(ValueError):
                        native_transcript.native_path(self.fixture.home, changed)

    def test_modern_ide_capture_and_missing_path_diagnostics(self):
        _, result = self.hook()
        self.assertEqual(result['assistant_capture'], 'transcript-unavailable-direct-stop-only')
        self.payload['generation_id'] = 'modern-generation'
        path = (self.fixture.home / 'AppData/Local/CodeBuddyExtension/Data'
                / 'synthetic-user/CodeBuddyIDE/synthetic-uid/history'
                / ('b' * 32) / self.payload['session_id'] / 'index.json')
        path.parent.mkdir(parents=True)
        self.payload['transcript_path'] = str(path)
        path.write_text(json.dumps({'requests': [{'id': 'modern-generation', 'state': 'running', 'messages': ['answer']}],
                                   'messages': [{'id': 'answer', 'role': 'assistant'}]}))
        _, result = self.hook()
        self.assertEqual(result['assistant_capture'], 'current-turn-observed')
        path.write_text(path.read_text().replace('running', 'complete'))
        (path.parent / 'messages').mkdir()
        (path.parent / 'messages/answer.json').write_text(json.dumps(
            {'id': 'answer', 'role': 'assistant', 'message': {'content': 'Only this future answer'}}))
        _, result = self.stop()
        self.assertEqual(result['local_queue']['state'], 'pending')
        self.assertEqual(self.staged[-1]['params']['event']['messages'],
                         [{'role': 'assistant', 'content': 'Only this future answer'}])

    def test_ide_persistence_lag_is_completed_by_background_after_start_wakes(self):
        path = self.native_file('.json')
        path.write_text(json.dumps({'messages': [{'id': 'assistant', 'role': 'assistant', 'isComplete': False}],
                                    'requests': [{'id': 'generation-1', 'messages': ['assistant']}]}))
        self.hook()
        with self.assertRaises(ValueError):
            self.stop()
        path.write_text(json.dumps({'messages': [{'id': 'assistant', 'role': 'assistant', 'isComplete': True}],
                                    'requests': [{'id': 'generation-1', 'state': 'complete', 'messages': ['assistant']}]}))
        messages = path.parent / 'messages'
        messages.mkdir()
        (messages / 'assistant.json').write_text(json.dumps({'id': 'assistant', 'role': 'assistant', 'message': {'content': 'Fully persisted IDE answer'}}))
        self.hook(hook_event_name='SessionStart')
        self.assertEqual(len(self.staged), 1)
        self.assertFalse(cb.resume_observed_assistant(self.fixture.home, self.core, native_transcript.marker(self.fixture.home, self.payload).stem))
        self.assertEqual(self.staged[-1]['params']['event']['messages'][0]['content'], 'Fully persisted IDE answer')

    def completed_ide_fixture(self):
        path = self.native_file('.json')
        index = {'messages': [{'id': 'answer', 'role': 'assistant', 'isComplete': False}],
                 'requests': [{'id': 'generation-1', 'state': 'running', 'messages': ['answer']}]}
        path.write_text(json.dumps(index))
        self.hook()
        index['requests'][0]['state'] = 'complete'
        path.write_text(json.dumps(index))
        native = path.parent / 'messages/answer.json'
        native.parent.mkdir()
        native.write_text(json.dumps({'id': 'answer', 'role': 'assistant', 'message':
                                     {'content': [{'type': 'text', 'text': 'Persisted terminal answer'},
                                                  {'type': 'reasoning', 'text': 'Do not collect'}]}}))
        return path, index, native

    def test_ide_terminal_request_accepts_stale_message_completion_flag(self):
        self.completed_ide_fixture()
        _, result = self.stop()
        self.assertEqual(result['local_queue']['state'], 'pending')
        self.assertEqual(self.staged[-1]['params']['event']['messages'],
                         [{'role': 'assistant', 'content': 'Persisted terminal answer'}])
        self.stop()
        self.assertEqual(len(self.staged), 2)

    def test_ide_stop_before_finalize_background_retries_stale_flag(self):
        path, index, _ = self.completed_ide_fixture()
        index['requests'][0]['state'] = 'running'
        path.write_text(json.dumps(index))
        with self.assertRaises(ValueError):
            self.stop()
        self.assertEqual(len(self.staged), 1)
        index['requests'][0]['state'] = 'complete'
        path.write_text(json.dumps(index))
        self.hook(hook_event_name='SessionStart')
        self.assertEqual(len(self.staged), 1)
        self.assertFalse(cb.resume_observed_assistant(self.fixture.home, self.core, native_transcript.marker(self.fixture.home, self.payload).stem))
        self.assertEqual(self.staged[-1]['params']['event']['messages'],
                         [{'role': 'assistant', 'content': 'Persisted terminal answer'}])
        self.hook(hook_event_name='SessionStart')
        self.assertEqual(len(self.staged), 2)

    def test_ide_nonterminal_request_rejects_even_complete_message(self):
        path, index, _ = self.completed_ide_fixture()
        index['messages'][0]['isComplete'] = True
        for state in ('running', 'cancelled', 'failed', 'unknown', None):
            index['requests'][0]['state'] = state
            path.write_text(json.dumps(index))
            with self.subTest(state=state), self.assertRaises(ValueError):
                self.stop()
            self.assertEqual(len(self.staged), 1)

    def test_ide_terminal_request_requires_complete_bound_message_file(self):
        _, _, native = self.completed_ide_fixture()
        for body in ('{', json.dumps({'id': 'different', 'role': 'assistant'})):
            native.write_text(body)
            with self.assertRaises(ValueError):
                self.stop()
            self.assertEqual(len(self.staged), 1)
        native.unlink()
        with self.assertRaises(native_transcript.PendingTranscript):
            self.stop()
        self.assertEqual(len(self.staged), 1)

    def test_ide_terminal_snapshot_changes_preserve_unconsumed_cursor(self):
        path, index, native = self.completed_ide_fixture()
        read = native_transcript.read_bound
        def racing_read(target, **kwargs):
            result = read(target, **kwargs)
            if target == native:
                index['requests'][0]['state'] = 'running'
                path.write_text(json.dumps(index))
            return result
        with patch.object(native_transcript, 'read_bound', side_effect=racing_read), self.assertRaises(ValueError):
            self.stop()
        self.assertEqual(len(self.staged), 1)
        row = metadata_io.private_json(native_transcript.marker(self.fixture.home, self.payload), cache=True)
        self.assertFalse(row['complete'])

    def test_ide_terminal_body_changes_preserve_unconsumed_cursor(self):
        _, _, native = self.completed_ide_fixture()
        read = native_transcript.read_bound
        def racing_read(target, **kwargs):
            result = read(target, **kwargs)
            if target == native:
                native.write_text(json.dumps({'id': 'answer', 'role': 'assistant',
                                              'message': {'content': 'Still changing'}}))
            return result
        with patch.object(native_transcript, 'read_bound', side_effect=racing_read), self.assertRaises(ValueError):
            self.stop()
        self.assertEqual(len(self.staged), 1)

    def test_snapshot_race_schedules_and_retries_without_another_hook(self):
        for changed_file in ('index', 'body'):
            with self.subTest(changed_file=changed_file):
                # Each subcase owns an independent observed future turn.
                case = Transcript()
                case.setUp()
                try:
                    path, index, native = case.completed_ide_fixture()
                    read = native_transcript.read_bound
                    changes = []
                    def race(target, **kwargs):
                        raw = read(target, **kwargs)
                        if target == native and not changes:
                            changes.append(True)
                            if changed_file == 'index':
                                index['unrelated_update'] = True
                                path.write_text(json.dumps(index))
                            else:
                                native.write_text(json.dumps({'id': 'answer', 'role': 'assistant',
                                    'message': {'content': 'Stable revised answer'}}))
                        return raw
                    spawn = Mock()
                    with patch.object(native_transcript, 'read_bound', side_effect=race):
                        _, result = cb.hook(case.fixture.home, io.BytesIO(json.dumps(dict(
                            case.payload, hook_event_name='Stop', stop_hook_active=False)).encode()),
                            core=case.core, defer=spawn)
                    self.assertEqual(result['status'], 'assistant-capture-deferred')
                    turn = native_transcript.marker(case.fixture.home, case.payload).stem
                    spawn.assert_called_once_with(turn)
                    self.assertEqual(len(case.staged), 1)
                    # Cause a second transient race inside the already-started worker.
                    changes.clear()
                    if changed_file == 'index':
                        index.pop('unrelated_update')
                        path.write_text(json.dumps(index))
                    else:
                        native.write_text(json.dumps({'id': 'answer', 'role': 'assistant',
                            'message': {'content': 'Intermediate answer'}}))
                    with patch.object(native_transcript, 'read_bound', side_effect=race):
                        self.assertTrue(cb.resume_observed_assistant(case.fixture.home, case.core, turn))
                        self.assertFalse(cb.resume_observed_assistant(case.fixture.home, case.core, turn))
                    expected = 'Persisted terminal answer' if changed_file == 'index' else 'Stable revised answer'
                    self.assertEqual(case.staged[-1]['params']['event']['messages'],
                                     [{'role': 'assistant', 'content': expected}])
                    self.assertFalse(cb.resume_observed_assistant(case.fixture.home, case.core, turn))
                    self.assertEqual(len(case.staged), 2)
                finally:
                    case.tearDown()

    def test_stop_schedules_only_exact_pending_ide_turn_without_blocking(self):
        path, index, _ = self.completed_ide_fixture()
        index['requests'][0]['state'] = 'running'
        path.write_text(json.dumps(index))
        spawn = Mock()
        _, result = cb.hook(self.fixture.home, io.BytesIO(json.dumps(dict(
            self.payload, hook_event_name='Stop', stop_hook_active=False)).encode()),
            core=self.core, defer=spawn)
        self.assertEqual(result['status'], 'assistant-capture-deferred')
        spawn.assert_called_once_with(native_transcript.marker(self.fixture.home, self.payload).stem)
        self.assertEqual(len(self.staged), 1)

    def test_deferred_capture_finishes_without_another_hook_and_deduplicates(self):
        path, index, _ = self.completed_ide_fixture()
        index['requests'][0]['state'] = 'running'
        path.write_text(json.dumps(index))
        with self.assertRaises(ValueError):
            self.stop()
        turn = native_transcript.marker(self.fixture.home, self.payload).stem
        self.assertTrue(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
        index['requests'][0]['state'] = 'complete'
        path.write_text(json.dumps(index))
        self.assertFalse(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
        self.assertFalse(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
        self.assertEqual(len(self.staged), 2)

    def test_default_expansion_preserves_pending_observed_project_completion(self):
        path, index, _ = self.completed_ide_fixture()
        index["requests"][0]["state"] = "running"
        path.write_text(json.dumps(index))
        spawn = Mock()
        _, result = cb.hook(self.fixture.home, io.BytesIO(json.dumps(dict(
            self.payload, hook_event_name="Stop", stop_hook_active=False)).encode()),
            core=self.core, defer=spawn)
        self.assertEqual(result["status"], "assistant-capture-deferred")
        turn = spawn.call_args.args[0]
        index["requests"][0]["state"] = "complete"
        path.write_text(json.dumps(index))

        original = self.value["scope"]
        expanded = dict(original, all_non_projects=True)
        changed = dict(expanded, exclude_roots=[str(self.fixture.home / "unrelated")])
        for scope in (changed, expanded):
            pin = digest(scope)
            self.value.update(scope=scope, approved_scope_sha256=pin, server_scope_sha256=pin)
            if scope is changed:
                with patch.object(native_transcript, "read_bound", side_effect=AssertionError("Changed scope must not read")):
                    self.assertTrue(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
                self.assertEqual(len(self.staged), 1)
            else:
                self.assertFalse(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
                self.assertEqual(len(self.staged), 2)

    def test_pending_completion_survives_many_attempts_and_revocation_without_reading(self):
        path, index, _ = self.completed_ide_fixture()
        index['requests'][0]['state'] = 'running'
        path.write_text(json.dumps(index))
        with self.assertRaises(ValueError):
            self.stop()
        turn = native_transcript.marker(self.fixture.home, self.payload).stem
        # Individual shared-worker attempts have no 30-second data expiry.
        for _ in range(31):
            self.assertTrue(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
        self.value['enabled'] = False
        with patch.object(native_transcript, 'read_bound', side_effect=AssertionError('Revoked content read')):
            self.assertTrue(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
        self.assertEqual(len(self.staged), 1)
        self.value['enabled'] = True
        index['requests'][0]['state'] = 'complete'
        path.write_text(json.dumps(index))
        self.assertFalse(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
        self.assertEqual(len(self.staged), 2)

    def test_deferred_never_retries_transport_or_queue_read_errors(self):
        path, index, _ = self.completed_ide_fixture()
        index['requests'][0]['state'] = 'running'
        path.write_text(json.dumps(index))
        with self.assertRaises(ValueError):
            self.stop()
        index['requests'][0]['state'] = 'complete'
        path.write_text(json.dumps(index))
        for error in (FileNotFoundError('synthetic'), json.JSONDecodeError('synthetic', '', 0)):
            with self.subTest(error=type(error).__name__), patch.object(cb, 'capture_messages', side_effect=error) as capture:
                with self.assertRaises(type(error)):
                    cb.resume_observed_assistant(self.fixture.home, self.core,
                        native_transcript.marker(self.fixture.home, self.payload).stem)
                capture.assert_called_once()
                spawn = Mock()
                with self.assertRaises(type(error)):
                    cb.hook(self.fixture.home, io.BytesIO(json.dumps(dict(
                        self.payload, hook_event_name='Stop', stop_hook_active=False)).encode()),
                        core=self.core, defer=spawn)
                spawn.assert_not_called()

    def test_deferred_cancelled_request_is_not_retried(self):
        path, index, _ = self.completed_ide_fixture()
        index['requests'][0]['state'] = 'running'
        path.write_text(json.dumps(index))
        with self.assertRaises(ValueError):
            self.stop()
        turn = native_transcript.marker(self.fixture.home, self.payload).stem
        self.assertTrue(cb.resume_observed_assistant(self.fixture.home, self.core, turn))
        index['requests'][0]['state'] = 'cancelled'
        path.write_text(json.dumps(index))
        with self.assertRaises(ValueError):
            cb.resume_observed_assistant(self.fixture.home, self.core, turn)
        self.assertEqual(len(self.staged), 1)

    def test_already_completed_ide_generation_is_not_a_future_capture_source(self):
        path = self.native_file('.json')
        path.write_text(json.dumps({'messages': [{'id': 'old-assistant', 'role': 'assistant'}],
                                    'requests': [{'id': 'generation-1', 'state': 'complete', 'messages': ['old-assistant']}]}))
        self.hook()
        self.stop()
        self.assertEqual(len(self.staged), 1)
        self.assertEqual(self.staged[0]['params']['event']['messages'][0]['role'], 'user')

    def test_unknown_history_outside_path_and_rotation_never_transfers(self):
        path = self.native_file()
        path.write_text('')
        with self.assertRaises(ValueError):
            self.stop()
        self.hook()
        path.rename(path.with_suffix('.old'))
        path.write_text('{"type":"assistant","message":{"content":"wrong new file"}}\n')
        with self.assertRaises(ValueError):
            self.stop()
        self.assertEqual(len(self.staged), 1)
        self.payload['transcript_path'] = str(self.fixture.home / 'unrelated.jsonl')
        with self.assertRaises(ValueError):
            native_transcript.native_path(self.fixture.home, self.payload)

    def test_marked_prompt_and_transcript_final_are_staged_exactly(self):
        path = self.native_file()
        path.write_text('')
        prompt = '[LocalOnly] synthetic question'
        answer = '[no-share] synthetic answer'
        self.payload['prompt'] = prompt
        self.hook()
        path.write_text(json.dumps({'type': 'assistant', 'message': {'content': answer}}) + '\n')
        self.stop()
        self.assertEqual([request['params']['event']['messages'] for request in self.staged],
                         [[{'role': 'user', 'content': prompt}], [{'role': 'assistant', 'content': answer}]])

    def test_redelivery_does_not_capture_an_older_excluded_generation(self):
        self.payload['prompt'] = 'LocalOnly: synthetic previous exclusion'
        native_transcript.observe(self.fixture.home, self.payload, self.core)
        file = native_transcript.marker(self.fixture.home, self.payload)
        row = native_transcript.metadata_io.private_json(file, cache=True)
        native_transcript.metadata_io.write(file, dict(row, excluded=True), cache=True)
        _, result = self.hook()
        self.assertEqual(result['status'], 'excluded-turn')
        self.assertEqual(self.staged, [])

    def test_sharing_question_keeps_both_sides_of_the_turn(self):
        path = self.native_file()
        path.write_text('')
        question = '为什么规则禁止跨项目共享？'
        self.payload['prompt'] = question
        output, result = self.hook()
        self.assertTrue(output)
        self.assertEqual(result['local_queue']['state'], 'pending')
        answer = '文档中的“仅限本项目”说明来源适用范围。'
        path.write_text(json.dumps({'type': 'assistant', 'message': {'content': answer}}) + '\n')
        _, result = self.stop()
        self.assertEqual(result['local_queue']['state'], 'pending')
        self.assertEqual([request['params']['event']['messages'] for request in self.staged],
                         [[{'role': 'user', 'content': question}], [{'role': 'assistant', 'content': answer}]])

    def test_explicit_sharing_text_is_captured_without_recall(self):
        path = self.native_file()
        path.write_text('')
        self.payload['prompt'] = '请不要跨项目共享这条信息，可以吗？'
        output, result = self.hook()
        self.assertEqual(output, {})
        self.assertFalse(result['data_transferred'])
        path.write_text('{"type":"assistant","message":{"content":"synthetic private answer"}}\n')
        self.stop()
        self.assertEqual([request['params']['event']['messages'] for request in self.staged], [
            [{'role': 'user', 'content': self.payload['prompt']}],
            [{'role': 'assistant', 'content': 'synthetic private answer'}],
        ])

    def test_body_shape_keeps_prompt_and_native_assistant_capture(self):
        path = self.native_file()
        path.write_text('')
        prompt = 'Synthetic configuration example password=example-only'
        self.payload['prompt'] = prompt
        output, result = self.hook()
        self.assertTrue(output)
        self.assertEqual(result['local_queue']['state'], 'pending')
        answer = 'Synthetic documentation: Bearer ' + 'synthetic' * 4
        path.write_text(json.dumps({'type': 'assistant', 'message': {'content': answer}}) + '\n')
        _, result = self.stop()
        self.assertEqual(result['local_queue']['state'], 'pending')
        self.assertEqual([request['params']['event']['messages'] for request in self.staged],
                         [[{'role': 'user', 'content': prompt}], [{'role': 'assistant', 'content': answer}]])

    def test_direct_stop_preserves_marked_assistant(self):
        self.hook()
        _, result = self.hook(hook_event_name='Stop', stop_hook_active=False,
                              last_assistant_message='[no-memory] synthetic private answer')
        self.assertEqual(result['status'], 'staged')
        self.assertEqual(self.staged[1]['params']['event']['messages'],
                         [{'role': 'assistant', 'content': '[no-memory] synthetic private answer'}])


if __name__ == '__main__':
    unittest.main()

class DeferredProcess(unittest.TestCase):
    def test_detached_shared_entry_has_no_inherited_host_pipes(self):
        from agent_brain_client.runtime import delivery
        for platform in ('darwin', 'win32'):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory() as temp, \
                    patch.object(delivery, 'sys', SimpleNamespace(platform=platform, executable=sys.executable)), \
                    patch.object(delivery.subprocess, 'DETACHED_PROCESS', 8, create=True), \
                    patch.object(delivery.subprocess, 'CREATE_NEW_PROCESS_GROUP', 512, create=True), \
                    patch.object(delivery.subprocess, 'Popen') as spawn:
                home = Path(temp).resolve()
                delivery.schedule_assistant_completion(home, 'a' * 64)
                tasks = [p for p in delivery.directory(home).glob('*.json') if p.name not in ('spawn.json', 'status.json')]
                self.assertEqual(len(tasks), 1)
                task = metadata_io.private_json(tasks[0], cache=True)
                self.assertEqual(task, {'schema': 1, 'harness': 'codebuddy-final', 'turn_id': 'a' * 64})
                command = spawn.call_args.args[0]
                options = spawn.call_args.kwargs
                self.assertEqual(command[:3], [sys.executable, '-I', '-B'])
                self.assertEqual(command[-2:], ['--device-home', str(home)])
                self.assertNotIn('a' * 64, command)
                self.assertEqual(options['stdin'], delivery.subprocess.DEVNULL)
                self.assertEqual(options['stdout'], delivery.subprocess.DEVNULL)
                self.assertEqual(options['stderr'], delivery.subprocess.DEVNULL)
                self.assertTrue(options['close_fds'])
                if platform == 'win32':
                    self.assertEqual(options['creationflags'], 520)
                else:
                    self.assertTrue(options['start_new_session'])
