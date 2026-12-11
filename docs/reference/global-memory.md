# Global automatic memory

The user-level entry supports local Codex workflows that deliver the official
UserPromptSubmit and Stop events. Cloud-orchestrated threads do not
run local command Hooks. Installing this entry does not prove native delivery;
new definitions use the host's normal Hook review/trust flow.

## Install/update the entry

```sh
sh bin/memory.sh global-install
sh bin/memory.sh global-status
```

Installation is repeatable and owns only a marked inline Hook block in the user
Codex config. Other Hooks, MCP tables and legacy hooks.json stay intact. Existing project definitions are preserved. After explicit unified-source approval, their future collection is stopped and handed to the shared router; their old data and outbox are retained without import or replay. Without expanded source approval the entry
returns before reading Hook stdin or accessing credentials. No new directory or
non-project conversation is collected merely because the entry was installed.

## Select sources once

An existing operator reference must be configured by the installation owner; it
reuses their existing SSH identity and verified host. It contains references,
never key material. Source setup previews a scope, then applies its exact digest.

```sh
sh bin/memory.sh global-configure \
  --include-root /absolute/personal-projects \
  --isolate-root /absolute/separate-projects \
  --exclude-root /absolute/company-work \
  --non-project-root /absolute/personal-notes
# Review the preview, then use the printed command:
sh bin/memory.sh global-configure --approve-scope PRINTED_SCOPE_SHA256
```

These are illustrative paths, not guessed exclusions. Include roots share one
personal memory namespace. Isolate roots keep repository memories separate;
those contexts can recall the personal pool plus their own project. A more
specific include/isolate rule wins; exclusions always win. Non-project contexts
are disabled unless a non-project directory is explicitly included. Worktree
exclusions check both checkout and repository location. No Git history, remote
configuration, native transcripts or chat database is read.

The preview declares future prompt/final-assistant text and necessary origin
metadata going to the existing Server and configured DeepSeek Flash. The Server
binds this exact expanded scope to the existing owner/device and cumulative
unlimited allowance. Existing usage is never reset; no billing top-up occurs.
Changing a source policy first fences collection. An unconfirmed operator result
leaves the fence in place and must be inspected before another apply.

The default is unified cross-project retrieval for approved future sources. Users do not mark each memory global. Retrieval uses the actual UserPromptSubmit question and verified source context; other-project conventions remain historical reference and never become current project rules. Explicit project-only/no-share markers exclude the turn from upload. No historical memory is imported or silently promoted.

For an owner who explicitly approves all local future conversations with no directory exclusions, configure `--include-root / --non-project-root /`. Directory approval is separate from per-memory relevance or applicability.

## Global and project Hooks

An installed project Hook handles its own host's events at the registered
project directory. A read-only project Hook handles recall for that host. A
stopped project Hook has no global fallback for that host. The other host
keeps its own project registration or approved global route.

Original Codex project delegations still apply. A retired Codex registration
from a confirmed handover is skipped so the approved global Hook can continue
collecting. These choices apply to new Hook events. Existing queues keep their
original identities and delivery routes.

## Use/control

```sh
sh bin/memory.sh global-status
sh bin/memory.sh global-recall
sh bin/memory.sh global-sync
sh bin/memory.sh global-stop
sh bin/memory.sh global-resume
sh bin/memory.sh global-uninstall
```

Global stop writes every retained project's local stop marker before contacting
the Server, then attempts each original remote stop independently. An incomplete
stop returns `global-memory-stop-unconfirmed` with exit code 2 and per-project
local/remote results; successful local stops stay in place while failed remote
stops can be retried explicitly. Existing stop markers are preserved. Approved global sources use separate local
project fences, so confirmed global resume restores their delegated routes while
preserving independent project stops made before or during the global stop.

Run recall from an approved context. It returns native-configured L1 results per namespace, independently assembled
L2/L3 and no L0, retaining provenance and source applicability. Recognized transport failures may return scope-bound
cached items marked offline/unconfirmed. Sync retries the original admitted
outbox operations, rechecking source exclusions and LocalOnly/recognized secret
patterns; it never invents a new model request ID to bypass uncertainty.

Global stop also requests stop for the registered legacy source. Resume preserves
markers that had already been stopped individually. A resume command cannot
activate an empty or unapproved expanded scope: it reports
`global-memory-activation-required` without accessing credentials. An approved
expanded source keeps its local stop fence until Server explicitly confirms
`schema:1` and `stopped:false`; missing confirmation or a denial reports
`global-memory-resume-unconfirmed` and exits nonzero. Legacy-only resume is
reported separately and does not claim expanded collection is enabled.
Uninstall removes only the
owned user-level Hook block and retains data, queues and other project entries.

For an existing source, directory edits with `global-configure` keep the current
local and Server pause settings. For example, `--exclude-root` replaces the
exclusion list and keeps the selected project and ordinary-directory scopes.
`scope_applied: true` confirms the edit, including while `collection_enabled`
is false. Use `global-resume` to resume the approved scope, including edits made
while collection was paused. Retry an unconfirmed edit with the same scope
options. `--activate-packet` explicitly enables collection using the original
device enrollment packet, for example after an interrupted first registration.

Directory exclusions apply before cache/upload/injection; previously excluded
origin data is filtered from later derived recall. LocalOnly markers and known
credential patterns provide an additional content gate, not a classifier for all
business confidential information. Company locations must be explicitly selected
for exclusion or left outside approved personal roots.

## Windows normal entry

The normal `& ./bootstrap/windows/install.ps1` flow now installs the owned inline Hook
and offers explicit local source selection and scope approval. See
[Windows installation stages](../installation/windows-stages.md). Deferring selection
keeps the Hook inert before reading its input. An unadmitted device receives a
metadata packet and a concrete Server-operator/activation task; no Mac source
approval is imported and no Server privileges are created.
