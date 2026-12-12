# 工具声明与固定启动器更新

> 当前维护；适用本次分层源码的执行布局。旧版本迁移经过保存在 [历史记录](../archive/0.6/tool-binding-migration.md)。

`application/tools/catalog.py` 是内容工具名称、schema、描述和 grant 过滤的唯一来源。安装计划、只读安装检查和 MCP 的 `tools/list` 使用这一合同；日常记忆检索统一为 `memory_query`。代码组织变化不增加原 read/put/artifact/ID 或采集范围。

安装器先核验目标包的完整成员和摘要，再从它自己的 catalog 计算声明。同一实现复用已加载模块；不同目标包通过有限时、有限输出的离线描述入口读取，不能用检查器版本的猜测清单代替。此机制只接受当前完整执行布局；没有旧九项、十项清单或历史路径的兼容例外。对应测试是 `test_content_install`、`test_platform_checkpoint`、`test_architecture`。

`adapters/installation/launcher_update.py` 负责 Mac/Windows 当前固定启动器的事务和中断恢复。只读检查不改登记。显式更新沿用原策略、信任锚、解释器、身份、权限和暂停状态，保留第三方配置和原请求队列。

受管 HTTPS 的 Codex 和 CodeBuddy MCP 使用同一个标准库单文件入口持有 stdio 和会话。业务进程按需启动。更新时，原业务进程处理完在途请求并退出，新进程核对已协商的协议、工具和缓存合同后接收后续请求。连接沿用已协商的传输协议和能力，工具表随接管的 Worker 更新。结果不明的写请求返回未知结果，客户端不自动重放。空闲后业务进程释放缓存租约，下一次请求可以启动兼容的已验证包。

如果新业务进程拒绝已协商的合同，会话可重新启动最近一次通过握手的 worker。即使后续更新覆盖了发布日志中的前驱，启动器仍在会话内记住这一个已授权入口。重启前重新核验登记、完整包内容和合同，不创建额外包副本或持久记录。

0.8.31 的 HTTPS 工具契约为 4，已验证的契约 3 包仍按各自的清单检查。0.8.30 的后台检查可单独激活 0.8.31，保留旧登记和旧会话。普通更新完成登记后，旧会话仍可能在 Worker 空闲退出后失去传输。仅启动一个独立 stdio 连接成功，不能证明原会话已刷新。归档和恢复在原 schema-1 队列中保留请求和回执，旧 Worker 无法读取新方法的队列项。缓存握手标记为 `content-ledgers-v2`。写过生命周期请求的设备须用支持该合同的 Worker 读取和重放队列，并保留原队列文件。

维护路径校验活动包与受管工具登记。启动检查可缓存需要改登记或切换 Worker 契约的候选，留给普通更新完成。普通更新完成包和登记后，用原会话下一次正常调用核对 Worker 及会话工具表。由宿主在已接收请求结束后安全刷新原会话。宿主未提供适用刷新入口或刷新结果不可证实时，保留未完成状态。

从 0.8.27 更新到单文件入口时，正常更新事务迁移原登记，宿主使用原生操作重新连接一次。随后普通业务文件增改沿用已有登记，由更新器完整校验包成员和摘要。原生 Hook 命令仍通过已登记包和原权限验证活动快照。正式同连接验收使用首版后的下一次普通业务更新。

Mac 的隔离回归通过 `test_mcp_single_entry_release` 使用精确 0.8.27 运行包和本地候选。检出须包含 `client-0.8.27-macos` 对象，按开发检查说明隔离 `HOME` 和 `CODEX_HOME` 后运行 `AB_REQUIRE_SINGLE_ENTRY=1 PYTHONPATH=src:.:tests python3.12 -B -m unittest -v test_mcp_single_entry_release test_mcp_worker_handoff`。

`tool_discovery` 报告活动包的工具声明、登记过滤和被过滤工具。MCP 的 `client_runtime.offered_tools` 表示实际 worker 提供的工具；CLI 无法观察 worker 或模型时保持 unknown。活动包、固定启动器、正在运行的 worker 和模型采用指令是四个独立状态，不能互相代替。

Windows 检查正式 0.8.25 的已登记运行包时，先核验完整文件清单和每个成员，再以该公开导出的精确清单摘要确认已审阅的 MCP 描述入口。工具 catalog 及其领域源码与当前包相同时，复用当前的纯工具声明计算。旧包中的描述入口由精确清单固定，当前 worker 的启动或租约变化不影响此计算。其它运行包沿用既有目标包描述入口。

## 已运行的旧启动器与工具列表刷新

[#241](https://github.com/goodname427/agent-brain-client/issues/241) 在隔离 Mac Codex 中用正式 0.8.31 作为起点。从同一会话通过普通更新激活同契约候选时，保留原固定入口可以切到新版 Worker。将候选的固定入口变更并刷新登记时，原连接仍运行旧 Worker，空闲退出后下一次只读无法分派。旧程序无法在已协商连接上启用未来的 `listChanged`。Codex App Server 的 `config/mcpServer/reload` 由宿主控制端调用，当前请求没有线程或服务选择参数。Codex 和 CodeBuddy CLI 的 `mcp` 命令均未提供指定服务重新连接的子命令。参见 [Codex App Server](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md#mcp-configuration-reload)及 [CodeBuddy CLI](https://www.codebuddy.ai/docs/cli/reference#mcp-commands-mcp)。

Mac ARM64 用正式包和由草稿 `6d74943` 构建的隔离 0.8.32 候选做了同会话对照。宿主使用发行版本和默认工具刷新行为，模型端点及数据为本机合成夹具。每组只运行一次当前公开 macOS 更新入口，立即发起同一会话的下一轮模型请求。

| 起点 | Codex App Server 0.171.0-alpha.13 | CodeBuddy Code CLI 2.185.0 |
| --- | --- | --- |
| 0.8.31 | 原登记不变，下一轮模型可见 13 项，`content_read(include_archived=true)` 由 0.8.32 Worker 完成。 | Agent 执行一次更新，原登记不变。下一轮通过默认延迟工具发现归档和恢复，并用 0.8.32 Worker 真正完成只读调用。 |
| 0.8.30 | 活动包和 13 项登记已更新，下一轮仍由 0.8.30 Worker 完成，模型只有 11 项工具。 | Agent 执行一次更新，活动包和 13 项登记已更新，下一轮仍由 0.8.30 Worker 完成，工具搜索找不到归档与恢复。 |

0.8.31 到候选的固定入口摘要、工具契约 4 和缓存 ABI 相同。保留这些边界可复用现有连接的温切路径。Codex 对照中在更新前已经接收的读取正常返回，随后新一轮切到 0.8.32。CodeBuddy 的无关 MCP 在更新前后只初始化一次。0.8.30 初始会话持有契约 3 和旧缓存 ABI。已运行的旧启动器不会采用新版登记、工具表或缓存合同。跨契约继续需要宿主能在原会话内只刷新 Agent Brain，保留用户权限和在途结果。以上对照没有通过该跨契约场景，也未覆盖 CodeBuddy IDE 或 Windows 原会话。

CodeBuddy Code CLI 2.185.0 的隔离 Agent 也执行了一次正式 0.8.30 → 0.8.31 更新。以 `--mcp-config` 显式载入原生登记文件时，宿主随后只重建 Agent Brain 连接。立即发起下一轮时工具尚不可用。延后读回时，同一会话的只读请求返回 0.8.31、`reload_required=false`，模型可见 13 项工具。无关 MCP 保持同一次初始化。按默认方式加载登记时，立即调用返回旧 Worker，延后对照仍显示旧工具表且调用失败。更新轮内调用按名称定向的 `WaitForMcpServers` 时，工具表仍为旧版。当前该接口不能作为新版工具已可用的确认。参见 [CodeBuddy 工具参考](https://www.codebuddy.ai/docs/cli/tools-reference)。

预先运行支持动态工具声明的固定入口后，隔离原型在初始化时声明 `tools.listChanged`。原 Worker 处理完已接收请求并退出后，启动器验证新 Worker，发布工具表，再发 `notifications/tools/list_changed`。空闲时，新候选也能触发这一过程。相同连接的实际宿主结果如下。

- **CodeBuddy Code CLI 2.185.0** 在默认延迟工具模式下自动重列工具。实验的 Agent 按精确命令权限调用合成更新，下一轮通过 `ToolSearch` 和 `DeferExecuteTool` 在原会话调用新版只读工具。两轮共用一次 MCP 初始化及同一固定入口进程。参见 [CodeBuddy 动态工具更新发行说明](https://staging-codebuddy.tencent.com/docs/cli/release-notes/v2.53.0)。
- **Codex CLI 0.171.0-alpha.13 的 App Server** 默认收到通知后未重列。隔离实例开启实验 `mcp_tool_list_changed` 且原会话已授权确切新增名称时，下一轮同一线程的模型请求可见并调用新版工具。只更新磁盘白名单时，原会话重列后仍过滤该名称。原会话明确禁用的名称继续不可见。参见 [Codex MCP 列表刷新实现](https://github.com/openai/codex/blob/main/codex-rs/codex-mcp/src/connection_manager.rs)。

原型覆盖同一缓存 ABI 下的新增工具、在途只读完成和空闲切换。正式采用前需核对跨 ABI 时的缓存租约、迁移失败和回滚，并通过实际工具调用确认宿主已采纳工具表。已授权工具过滤及明确禁用需继续生效。CodeBuddy IDE、Windows 原会话和旧固定入口的一次迁移仍待实测通过。[MCP 工具列表通知](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#list-changed-notification)

### 正式 0.8.30 的兼容边界

三个独立 Mac Codex 线程分别用正式 0.8.30 启动，再各走一次当前公开更新入口。测试候选均由 0.8.30 发布树构建，临时本地渠道标为 0.8.32。固定入口字节、原生登记和它的绑定摘要在每组更新前后相同。更新均退出 0，隔离活动包指向各自的候选。原线程的实际只读结果如下。

| 候选唯一的 Worker 差异 | 原线程首次读取与 4 秒后复查 |
| --- | --- |
| 同一工具契约 3、同一缓存 ABI，Worker 文件及包版本变化 | 两次均由候选 Worker 返回，仍为契约 3 和 11 项工具。 |
| 只换缓存 ABI 标记，工具契约和 schema 不变 | 两次均由 0.8.30 Worker 返回，`reload_required=true`。 |
| 只给 `content_read` 的 schema 加一个合成可选字段，名称、契约编号和缓存 ABI 不变 | 两次均由 0.8.30 Worker 返回，`reload_required=true`。 |

旧连接的两个兼容检查各自能阻止切换。公开更新入口只能准备和激活候选、维护登记。已运行的固定入口拥有 stdio，并保留初始化时的工具契约和原生绑定。用契约 3 的兼容 Worker 可以移交原连接，但原模型仍只有 11 项。要让旧会话采用契约 4，当前受测宿主需要提供原会话内针对 Agent Brain 的刷新能力。

0.8.32 的默认路径继续使用现有同契约温切。[独立评审补丁](https://github.com/goodname427/agent-brain-client/commit/0268f7c0fc83c8657b8df798a3effa269df20923)的默认行为保持原工具合同。提前部署且由适配层接入动态能力的固定入口，仅在协议、缓存身份和 ABI 相同且旧工具 schema 保持时接纳新增工具。它等待在途请求结束，验证并接纳新 Worker，再发布工具表和通知。已预先部署该原型的 CodeBuddy CLI 用默认用户登记与默认延迟工具模式实测，Agent 完成合成更新后原会话下一轮调用新增只读工具，整个过程只有一次初始化。默认 Codex 在预先允许两个合成名称的条件下仍未重列。补丁覆盖固定入口的协议和请求交接。正式接入还须维持各宿主的原有授权和登记校验，并通过实际调用证明采用了工具表。跨缓存 ABI 仍需安全迁移路径及宿主支持。


### #269 工具表更新与原会话

支持工具表更新的固定启动器在 `initialize` 声明 MCP `tools.listChanged`。通过协议、能力、缓存身份和 ABI 校验后，启动器等待已接收请求完成，启用新 Worker，更新 `tools/list` 并发送 `notifications/tools/list_changed`。宿主继续使用缓存工具表时，既有且获准的兼容调用仍可直接由新 Worker 处理。工具退出当前 Worker 或受管登记后，缓存调用会收到 MCP 错误。新必填参数缺失时按新契约返回错误，原请求参数原样交给 Worker。

普通更新可以同时提交新包和新工具登记。保持同一策略、受管宿主命令身份和已验证启动器字节时，旧进程继续使用该连接，并等待新登记和活动包通过验证。已经运行的旧版启动器仍使用原始规则。首次迁移需从宿主读取新的 MCP 登记并连接一次；之后的兼容更新复用同一连接。宿主是否已重新发现工具需读回确认。宿主尚未采纳变更通知时，按宿主支持的 MCP 刷新流程操作。

### #283 更新回执与宿主采纳

使用本版本正式安装器源码或包含本改动的官方 main 操作更新。Windows 和 Mac 的 `update` 使用调用方检出的安装器源码（必要时换回登记的 Python，仍执行同一份源码），不会为了维护自动切换到新的源码 checkout。若从旧源码更新，旧 updater 不会提供以下新增回执；已经升级且工具仍旧时直接按宿主刷新，不要再跑一次更新。

普通更新对比更新前后已验证的 MCP 登记工具名称集合。名称变化时，更新结果的 `reload_check.host_tool_list_refresh` 为 `pending-verification`，并告知先看同一会话实际可见工具是否与 `offered_tools` 一致。若还没采纳变更，在在途调用结束后走宿主正常的 MCP 刷新（Codex 桌面为「设置 → MCP servers → Restart」），无需再执行更新。名称未变不提示此次更新需要刷新工具名单。更新器不能观察宿主会话，不把宿主是否刷新误报为已确认。

`client_runtime.reload_required` 仅表示 MCP Worker（`reload_required_scope=mcp-worker`）；`false` 不表示宿主已更新工具名单。`host_tool_visibility` 保持未知，由同一会话读回核实。固定入口已有的 `notifications/tools/list_changed`、请求排空和授权过滤保持不变，避免仅为报告变化而更换运行中的启动器。

### #321 从正式 0.8.51 保留原连接

原连接用它启动时的固定入口执行本机 `--private-stdio plan`。如果更新将登记切到字节不同的固定入口，旧入口即使还能完成在途请求，也会拒绝为新包生成 Worker 计划。旧连接排队的新请求无法分派。原进程无法在升级后加载不同的固定启动器代码；要让正式 0.8.50 和 0.8.51 的原连接采用本次兼容候选，候选保留这两版的同一份固定入口，继续核验包、登记、权限、协议和缓存 ABI。

`reload_check.fixed_mcp_launcher_changed` 比较更新前后已验证的固定入口摘要。只变登记路径或工具名称时，只要入口字节相同，结果就是 `false`。只读检查、恢复先前未完成的启动器事务，或任一侧无法确认时保持 `null`。该字段描述磁盘登记，原连接实际运行的 Worker 仍用新一轮的 `client_runtime` 核实。发布前可用 `test_mcp_single_entry_release.PublishedMacMigration.test_official_0851_hands_off_on_the_original_fixed_launcher` 从正式 Mac `client-0.8.51-macos` 对象复验。

Worker 已空闲退出时，0.8.51 固定入口只能由下一条宿主请求唤醒。Client 可以在同一连接交接 Worker、继续执行工具权限并发送标准工具变更通知。Codex 何时重新请求并向模型发布工具表取决于宿主。在本机 Codex 默认设置下，用实际模型请求核对工具表，收到通知本身不能完成验收。

Mac 桌面随附的 Codex App Server `0.176.0-alpha.10` 隔离复测使用正式 0.8.50、普通更新入口和通过本地渠道提供的兼容候选。全程只有一次 MCP 初始化。在途读取由旧 Worker 完成，新读取由候选处理，两项退役工具均被拒绝。候选在下一轮开始前已发送工具变更通知。更新后按原 `threadId` 调用 `mcpServerStatus/list`，两种 `detail` 均返回 8 项，线上的 `tools/list` 仍只有初始化时的一次，模型请求为 8 → 8 → 8。正式 0.8.51 到候选的 6 → 6 用例用来核对原连接交接。

`mcpServerStatus/list` 可读原连接状态。`config/mcpServer/reload` 排队重建 MCP 连接。`experimentalFeature/enablement/set` 无法在受测进程中启用 `mcp_tool_list_changed`，独立发行版 `0.177.1` 仍默认关闭该开发中功能。Codex 支持默认原连接重列后，用原样的 0.8.50 运行包重跑普通更新，在同一次初始化后的原连接上确认发出通知、第二次 `tools/list` 返回 6 项、第一轮模型请求只含 6 项。同步验证在途读取、退役工具拒绝及 0.8.51 连续性。[App Server 接口](https://learn.chatgpt.com/docs/app-server#permissions-and-request-routing) · [Codex 0.177.1 功能定义](https://github.com/openai/codex/blob/rust-v0.177.1/codex-rs/features/src/lib.rs#L1965-L1970)

对已加载的隔离线程调用 `thread/resume` 并传入功能覆盖值时，随附 App Server 返回原线程，原连接仍只初始化一次，收到通知后没有重列。源码对有订阅者的已加载线程忽略配置覆盖。无订阅者的空闲线程可能被销毁重建。另一组隔离对照以一次 `server/discover` 协商 MCP `2026-07-28`，在 `tools/list` 声明 `ttlMs: 0` 和 `cacheScope: private`。保留同一 stdio 进程时，下一轮仍使用旧目录。从正式 0.8.50 启动的连接已协商旧协议。Codex 需要在处理同一连接的工具变更通知后失效该连接的工具缓存，并在下一轮构建模型工具声明前用该连接重列、按会话授权过滤。[已加载线程的 resume 实现](https://github.com/openai/codex/blob/rust-v0.176.0-alpha.10/codex-rs/app-server/src/request_processors/thread_processor.rs#L4898-L4952) · [MCP 缓存提示](https://py.sdk.modelcontextprotocol.io/client/caching/)

Mac 桌面 `26.1209.22210` 随附的 App Server `0.177.1` 仍默认关闭重列，`0.177.3` 的默认值也相同。用隔离配置演练开启宿主重列后的实际升级，仍从正式 0.8.50 走普通更新入口，在更新返回约 0.28 毫秒后提交首轮，未等工具表或旧读取回执。MCP 只初始化一次。原连接在首轮内发出 `tools/list` 并获 6 项，模型工具数为 8 → 6 → 6。旧在途读取完成，候选完成保留工具读取，两项退役工具被拒绝。第一条通知在更新返回前已送到桌面宿主，现有重列实现随后在构建第一轮模型请求时读取了新版目录。[Codex 0.177.3 功能定义](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/features/src/lib.rs#L1965-L1970) · [Codex 0.177.1 重列实现](https://github.com/openai/codex/blob/rust-v0.177.1/codex-rs/codex-mcp/src/connection_manager.rs#L293-L333)

只启用该功能的晚通知对照使用两个合成工具。首轮模型请求先到，工具数为 2 → 2 → 1。要覆盖通知晚到的情况，宿主在普通回合取得工具快照时也需要能够让原连接立即重列，例如在可动态变更的受管 stdio 目录待核验时重取，并用原允许、拒绝规则过滤。正式宿主交付后，用原生默认行为复验，不在测试脚本里等待通知、先调用工具或重连。

CodeBuddy CLI 可能在握手期间并行发送 `initialize` 和 `tools/list`。旧 Worker 返回 `-32002`，宿主可能漏掉启动目录。受管 CodeBuddy Worker 在完成协商后直接返回原授权过滤后的目录，调用仍须等 `notifications/initialized`。CLI `2.180.0` 和 `2.191.0` 从候选启动后都能发现 6 项并完成读取。`2.191.0` 从正式 0.8.50 运行包沿原连接更新时，启动目录为空，首个后续模型工具搜索仍读到旧的 8 项。旧包收到的首个 `tools/list` 经夹具延后的对照中，`2.180.0` 复现了 8 → 6。正式旧进程已经处理过的握手无法由候选补写。

在 CLI `2.191.0` 的完整升级时序里，原样转发和仅顺序化初次握手两组各只初始化一次。首个更新后工具搜索分别在更新返回约 0.06 秒及 0.33 秒开始，首条通知约在 1.48 秒及 4.04 秒送达。宿主随即在同一连接发出 `tools/list`，待 Worker 接管后获得 6 项，后续模型搜索也见到 6 项。另一组对照保留宿主握手顺序，在模型已见 8 项后走普通更新，等线路上实际返回 6 项再启动下一轮。模型工具数为 8 → 6 → 6，旧在途读取完成，后续读取由候选处理。对照仅读取线路结果，普通更新入口没有等待该结果。

0.8.50 固定入口异步观察登记和活动包，并在安全交接后转发新版目录。该入口没有为更新器提供逐连接的目录就绪回执。后续若增加就绪协调，需要由宿主在发送下一轮前确认该连接已重列，或由预先部署的固定入口提供带版本的目录就绪状态给宿主消费。两条路径都要保留在途请求完成，并通过宿主真正收到的 `tools/list` 结果和下一轮模型声明验证，避免把 `update` 返回或等待固定秒数当作目录已经刷新。

真实宿主复测隔离配置、HTTPS 对端和模型接收端。协议证据记录方向、方法、工具数和结果状态，模型接收端只比对工具声明。Windows 0.8.50 和 0.8.51 运行包的固定入口与候选字节相同。按 #321 当前范围跳过 Windows Codex 原连接验收，Windows 候选检查仅覆盖构建与固定入口校验。


### 从 0.8.48 迁移到修复后的固定启动器

Mac Codex 0.8.47 升 0.8.48 时，旧启动器把工具目录的版本编号 4→5 判为连接不兼容，拒绝新 Worker 并回退。修复取消编号相等检查，继续按已协商协议、能力、缓存身份和 ABI、登记绑定以及实际工具声明核验接管。用 `tools/list` 和真实调用核对新工具及退役工具，保持登记的授权过滤。

普通更新会把登记指向修复后的启动器。已经运行的启动器仍持有原连接和已加载代码。首次迁移需要由宿主接纳新登记并建立一次连接才会使用修复，已经支持的后续 Worker 滚动更新可在同一连接接管。即使 Worker 已换，宿主是否采纳工具列表通知仍需单独核对。
