# Personal Agent

[English](README.en.md) · [下载发布包](https://github.com/Bai-qiyu/personal-agent/releases) · [MIT](LICENSE)

把电脑上已经登录的 AI 助手放进同一个房间。让 WorkBuddy 提方案、Codex 找漏洞，再请另一个成员接手。成员能读取房间公开记录和固定的公共记忆，你可以在网页、终端或支持本机 stdio 的 MCP 客户端继续讨论。

**1.0 RC10 公开预览 · Windows x64 / Linux / WSL · MIT 开源**

[下载 Windows 网页版](https://github.com/Bai-qiyu/personal-agent/releases/download/v1.0.0-rc.10/personal-agent-web.exe) · [终端版、Python 单文件及 SHA-256](https://github.com/Bai-qiyu/personal-agent/releases/tag/v1.0.0-rc.10)

1. 在同一系统安装并登录至少一个支持的客户端。Windows 版已包含 Python，模型和厂商 CLI 需另备。
2. 双击 `personal-agent-web.exe`，新建房间，选择成员和人数。**默认自动授权可能允许执行命令和修改文件。** 首次体验建议在空白房间将顶部权限切到「逐项审批」，只使用可信内容。详见下方适用范围。
3. 试试点名让第一位成员「给我的记账应用想两个中文名字，每个不超过四个字」。再点名第二位成员「从刚才两个名字里选一个，指出一个容易误解的地方」。观察第二位成员能否沿用上文。

房间记录保存在本机。调用时，相关消息和上下文会交给所选客户端处理，可能发送到厂商服务并消耗各自账号额度。不同账号间无法转移余额。

## 网页权限审批

Codex 和 AGY 在网页版分别使用 App Server 和 ACP。每轮启动独立进程并续用原会话，自动连接本机的房间 MCP 看板，无需手工注册。看板令牌只对应一个活动成员。终端、外部 MCP 调度和其他厂商仍使用原来的方式。

点击聊天区顶部的 **自动授权** 切换权限。仅对本次网页服务中的该房间有效，服务退出后所有房间（包括旧房间）恢复自动授权。请仅使用可信的本机程序和成员。

- **仅看板免审** 允许内置看板读写、任务、发现、邀请和唤醒操作，唤醒会消耗订阅。组队规则依然生效。
- **逐项审批** 由你处理原生客户端发来的请求。可单独允许当前成员本次调用的常规看板操作，邀请和唤醒仍需确认。
- **自动授权（默认）** 还自动同意支持的命令、文件、网络、MCP 工具和 Codex 本轮权限请求。可能修改或删除文件、联网或使用本机凭据。不会自动写入长期规则。只在可信项目中启用。

只有厂商发来审批请求时才能处理。手动选择长期授权可能影响厂商之后的其他会话。审批期间其他成员继续工作，仍受房间总时限约束。停止、超时和调用结束后旧请求失效。系统拒绝、组织策略、需输入内容的外部表单和登录仍需单独处理。原生模式只记录客户端实际报告的用量，AGY ACP 暂未计入 Token。若旧客户端不支持新协议，可在启动网页前设置环境变量 `PERSONAL_AGENT_LEGACY_WEB=1` 恢复原调用方式，届时不提供网页审批。

## RC10 源码快速启动

在仓库目录执行 `python3 main.py --web`，Windows 可用 `py main.py --web`。只需 Python 3.10 及以上。普通推送运行源码及 Python 单文件测试，只有手动触发 GitHub Actions 才构建 Windows EXE。原有 EXE 和注册的 MCP 不会自动升级。源码默认使用仓库目录存放房间，打包版默认使用 `~/.local/share/personal-agent`。建议先用新房间体验。升级旧房间前请备份，成员变更后不要再用旧版打开。

- **新建房间** 会自动发现 11 种主流客户端，可重新扫描。Codex、AGY、Claude Code 和 DSH 支持原生会话。前三者可主动检查登录，DSH 请在桌面端确认。检测和登录都不能保证有模型权限，调用结果以实际回复为准。
- WorkBuddy Code、Gemini CLI、OpenCode 和 GitHub Copilot CLI 使用实验性纯文本模式，读取标准输入和公开上下文，模型由本机管理。Kimi、Aider、Pi 仅检测，需配置可信的文本适配器。Windows 的部分 npm 启动脚本需要另行指定原生程序。仅使用信任的程序，文本模式下全部标准输出都会公开给团队。
- **成员卡片 → •••** 支持暂停、恢复、复制、替换及移除。暂停时跳过消息，不补发。复制沿用模型配置，另开会话。替换保留成员编号、目录和任务，换用新厂商的默认配置，原生会话不跨厂商复制。
- **移除** 必须选择其他未暂停成员。空闲时一次性保存公开摘要、移交未完成任务的接手人标记、保留原文件与历史用量。接手人在下次调用时读取摘要，仍需认领任务。交接记录保存失败时不移除。最后一人可以替换。编号不会循环复用。
- **邀请设置** 默认逐次确认。原生成员可以通过看板 `discover` 查询本轮候选并用 `invite` 提议。网页勾选授权类型并设置人数上限后，本轮结束时符合条件的新邀请会自动加入。仅限同机可信成员，这些设置属于协作规则，无法隔离操作系统权限。加入不会触发模型调用。
- 终端命令包括 `/pause codex-1`、`/resume codex-1`、`/duplicate codex-1`、`/replace codex-1 dsh` 和 `/remove codex-1 agy-1`。MCP 使用 `manage_member`，移除时 target 填交接人，替换时填厂商 ID。用 `read_messages` 返回的 provider 和 next_members 判断当前类型及下一个编号。

## 第一次使用

先在运行 Personal Agent 的系统中安装并登录至少一个 CLI。参考 [Codex CLI](https://developers.openai.com/codex/cli/) 和 [Antigravity CLI](https://antigravity.google/docs/cli/getting-started/)。Windows 和 WSL 分别保存 CLI、账号配置和房间。模型使用对应账号的额度。

### 图形界面

Windows 双击 **personal-agent-web.exe**。终端版可在首页输入 **w**，或运行 `personal-agent.exe --web`。Linux 使用 `python3 personal-agent.pyz --web`，源码版使用 `python3 main.py --web`。浏览器没有自动打开时，可复制控制台打印的完整地址到同一台电脑的浏览器。

- 选择左侧房间或新建房间。在底部选择全体或单个收件人。Enter 发送，Shift + Enter 换行。消息会调用成员本机已登录的 CLI。
- 点成员卡片的模型按钮选择模型和推理强度。订阅额度按需查询。任务页读取房间看板。公共记忆在每次调用时提供给成员。交接会唤醒指定成员并使用额度。
- 导入历史仅接受主动选择的文本，保存为共享资料。网页文件上限 750000 字节。用终端版管理 MCP 和搜索原生历史。网页和终端共用同一数据目录，同时操作同一房间时先退出占用该房间的终端。
- 服务只绑定 127.0.0.1 随机端口。不要转发地址或分享带有访问凭证的启动链接。关闭浏览器不停止任务。请用左下角电源按钮退出，所有网页关闭且无工作约十分钟后服务自动退出。小屏布局适用于同机窄窗口，不开放局域网访问。

### 在已有房间添加成员

在空闲房间的 **团队成员 → 添加成员** 选择本机程序。可以再加一位同厂商成员，例如 `codex-2`，每间房最多 6 人。检测到程序只代表找到了文件，使用前请在对应客户端登录。加入后可读取房间历史和文件，后续群发会消耗对应账号的额度。加入本身不会发消息或重放旧任务。

- **在群里请成员邀请人**。例如「@codex-1 请邀请 DSH 一起评审」。成员可以用看板的 `invite dsh "评审方案"` 提议邀请。等房间空闲，点击邀请消息里的 **查看邀请 → 加入房间**。默认需要确认。若客户端不能执行看板工具，直接用右侧按钮即可。
- **在外部 Codex 里直接操作**。用新版终端程序重新注册 personal-agent MCP，重启 Codex。可以说「用 personal-agent 查看 review 房间成员。若还没有 DSH，请加入 dsh-1，先别发消息」。MCP 客户端可直接增员，建议保留工具审批。房间若由另一个终端占用，请先退出那个终端。
- **在终端里操作**。输入 `/add` 查看检测结果，`/add dsh` 添加一位成员。每次执行会追加一人。

### 通用 MCP

支持本机 stdio 的客户端可以运行本程序加 `--mcp`，也可在网页「连接 MCP」复制配置，或执行 `python3 main.py --register generic`。客户端使用同一套房间工具。只授予可信客户端，这些工具可以读写房间、启动消耗额度且有本机操作权限的成员。默认不开放跨项目历史。

仅支持远程 HTTP 的客户端需要额外连接器。能调用 MCP 和能作为被调度成员是两项独立能力。已配置的本地成员也可以通过 MCP 创建，例如 `create_room` 传入 `{"room":"review","codex":0,"agy":0,"local_review":1}`。配置变更后请重启 MCP 服务刷新工具参数。

### 可选连接器示例 · 豆包电脑版

豆包电脑版通过 CLI 连接器调用 mcporter，再由它启动上述 stdio 服务。无需公网端口。该插件用于从豆包发起协作，无法让房间自动调用豆包会员。客户端需支持个人插件、本机命令及用户目录访问。

1. 在运行 Personal Agent 的系统准备 Node.js 24。按[豆包开发指南](https://open.doubao.com/document/plugin-docs-center/build/prepare-dev-env-dbx-cli)安装 `npm install -g @doubao-dev/cli mcporter@0.18.0`。
2. 运行 `python3 main.py --register doubao`，会更新专用配置 `~/.config/personal-agent/doubao.json` 并另建插件目录。程序路径需保留。重复生成时保留旧工程，已绑定账号时优先更新原工程。
3. 在 PowerShell 或 Bash 验证 `mcporter --config "$HOME/.config/personal-agent/doubao.json" call personal-agent.list_rooms --output json`。Windows 若脚本受限，请用 mcporter.cmd 和 dbx.cmd。
4. 进入输出的 doubao-plugin- 开头的子目录，执行 `dbx auth login`。核对 plugin.json、project.json、com.doubao/cli.json 和 skills 下的说明，确认后执行 `dbx upload` 保存到自己的豆包账号。不要上传父目录、本机配置或房间数据。
5. 在豆包电脑版启用插件，先问「用 Personal Agent 列出房间」。再点名房间和成员发起协作。看到 note_id 仅代表消息已提交，需要 read_messages 核对实际回复。停用时在豆包禁用插件并移除专用配置。

### WorkBuddy 双向接入（实验）

- **房间调用 WorkBuddy Code**。在运行 Personal Agent 的系统中按[腾讯安装指南](https://www.workbuddy.cn/docs/cli/installation)安装 CLI（例如 `npm install -g @tencent-ai/codebuddy-code`），运行 `codebuddy` 登录并确认账号。网页新建房间或添加成员时选择 WorkBuddy Code。终端可用 `/add workbuddy`，MCP 创建房间可传 `workbuddy=1`。未发现时可用 `WORKBUDDY_BIN` 指定命令绝对路径。桌面应用本身不能替代 CLI。
- **WorkBuddy 桌面调用房间**。在同一系统的 Personal Agent 网页点击「连接 MCP」复制配置，或执行 `python3 main.py --register workbuddy` 输出配置。将 personal-agent 条目合并到 WorkBuddy 自定义 MCP 的 mcpServers 中，保留已有服务。程序路径应保留。默认不开放跨项目会话导入。启用后该客户端能读写本机房间并调用其他成员，可能消耗额度。
- **验证**。在 WorkBuddy 中说「用 personal-agent 列出我的房间」，然后指定房间说「请让 codex-1 评审方案，用 read_messages 等到它回复后再总结」。定向发送可避免同一腾讯账号再次被群发唤醒。
- **边界**。房间内的 workbuddy-1 每轮获取近期消息、公共记忆和交接资料，使用 CLI 当前模型，仅返回文本。关闭内置工具及其他 MCP，避免递归调度。暂不续接桌面私聊、不监测腾讯积分。登录和计费以腾讯客户端为准。

### 接入其他本机 Agent（实验）

只要某个可信程序能从标准输入读取一次 UTF-8 请求，运行完将最终纯文本答复写到标准输出并以 0 退出，就能作为通用成员使用。程序应自行处理登录和权限。仅有图形界面或只提供 MCP 工具的应用需要另外的适配器。

在当前系统的用户主目录创建 `~/.config/personal-agent/agents.json`。Windows 对应 `%USERPROFILE%\.config\personal-agent\agents.json`。以下是格式示例，请换成实际程序的绝对路径和固定参数。

```json
{
  "local_review": ["C:/Tools/reviewer.exe", "--stdin"]
}
```

程序名以 `local_` 开头，后接 1–24 位小写字母、数字或下划线，以字母起始。Linux 也可配置 `["/usr/bin/python3", "/opt/agents/reviewer.py"]`。不经 shell，不支持 bat 或 cmd。重新打开 **新建房间** 或 **添加成员** 就能选择，也可通过 MCP 添加 `local_review-1`。更改同名配置会影响所有使用它的房间。请用 RC6 或以上版本打开这些房间。

- 每次以成员独立目录为工作目录，输入含公共记忆和最近至多 12 条消息（消息 JSON 合计最多 10000 字符）。超长时优先保留本轮请求，放不下时提示拆分。标准输出最多 128000 字节，全部会被当作公开答复。请关闭调试输出和思考过程。
- 通用成员可以接收点名、群发和交接。每次启动新进程，不自动恢复原生会话，不读取模型列表、Token 或订阅额度。模型由本机配置决定。
- 只配置自己信任的程序，不要在参数中存放密钥。自定义程序继承本机用户权限和环境变量，独立目录无法隔离系统权限。网页与 MCP 只能选择预先配置的名称，不能提交命令行或修改此配置。

设计参考 [Happy 的 Agent 注册表](https://github.com/slopus/happy/blob/main/packages/happy-cli/src/agent/core/AgentRegistry.ts) 和 [CCCC 的多入口成员管理](https://github.com/ChesterRa/cccc/blob/main/README.zh-CN.md)。

### 使用 DeepSeek Harness（DSH）

1. 在 Windows 的 DeepSeek Harness 桌面应用里登录。Personal Agent 可发现默认安装目录下的桌面 CLI，无需全局安装或导出密钥。其他位置可用 `DSH_BIN` 指向 DeepSeek Harness.exe 或可直接执行的 dsh。
2. 网页新建房间时把 DeepSeek Harness 设为 1。已有房间可在空闲时点成员下方的 **添加成员**，选择 DeepSeek Harness，确认后加入一位成员，不会自动唤醒。成员可读取房间公开记录及文件，后续群发会使用 DeepSeek 账号额度。请使用 RC5 或更新版本打开含 DSH 的房间。
3. 在收件人下拉框选 `dsh-1` 或选全体。默认使用 `deepseek-flash`，模型候选另有 `deepseek-v4-pro`，推理强度支持 off、low、high、max。具体权限以账号实际调用为准。DSH 自行管理版本和登录。账户额度请在桌面应用查看。

命令行新建示例为 `python3 main.py --room deep --codex 0 --agy 0 --dsh 1 --dsh-effort low`。MCP 的 create_room 可传 `dsh=1`。DSH 不会自动加入历史房间。暂未提供 DSH 原生历史导入、用量统计或向 DSH 注册 MCP 的入口。

本适配使用 dsh 的 headless 模式和临时 --patch 选择 deepseek-account 路由，认证由 DSH 处理。它使用 workspace-write 并额外允许当前房间目录。每位成员在自己的工作目录续用原生 Session。和其他成员一样，DSH 可能将房间内容发送给模型。Personal Agent 不会把 DSH 中间思考事件写入看板或 JSONL。DSH 仍会按自身规则保存会话。

### CLI 版本与更新

网页左侧 **CLI 版本与更新** 显示实际命令、版本、来源和检查进度。点 **立即检查** 可主动刷新。终端首页使用 `/versions` 和 `/update`。不联网检查时用 `--doctor` 查看本机选择。

- 每次调用都重新发现已安装的 Codex、AGY、Claude Code，比较各自可启动的版本号。检查 PATH、用户安装目录、支持的 VS Code 扩展目录和本程序管理的副本。版本探测有短暂缓存，文件变化立即重新检查。同版本正式版优先于预览版。若本地存在更高版本号的预览版，也可能选中。
- 版本页和 `--doctor` 也会显示已发现的 WorkBuddy Code（codebuddy）、Gemini CLI、OpenCode 和 GitHub Copilot CLI。它们使用房间实际选中的启动方式读取 `--version`，由各自的安装工具管理更新。自定义成员只显示程序路径，不执行版本探测，也不展示启动参数。
- 启动后在后台查询已安装的 Codex、AGY 和 Claude Code 的官方稳定版，正常情况下每家每天检查一次。Codex 和 Claude Code 使用 npm 官方平台包，AGY 使用官方更新清单。下载可能达到数百 MB。先校验 SHA-512 及启动版本，再让新调用使用新版。下载或验证失败时继续使用已有客户端，未安装的厂商跳过。运行中的工作不因更新中断或重放。客户端版本与模型权限相互独立。
- 新版存入 `~/.local/share/personal-agent/cli/<厂商>/<版本>/`，跨房间共用，Windows 和 WSL 分开。保留旧版目录，不覆盖系统 npm、VS Code 插件和全局 PATH。仅在所有任务和程序退出后清理不需要的旧版本目录。更新 CLI 不会更新 Personal Agent 自身。
- `PERSONAL_AGENT_AUTO_UPDATE=0` 关闭后台更新。默认安装位置的 `AGY_BIN` 等路径参与比较。自定义脚本或非标准路径优先并跳过自动更新。设置 `PERSONAL_AGENT_PIN_BIN=1` 可严格沿用显式指定的 `CODEX_BIN`、`AGY_BIN`、`CLAUDE_BIN`。请只使用可信的 PATH 和客户端。
- 实现参考 [Happy 的 Codex 启动逻辑](https://github.com/slopus/happy-agent/blob/d8ae6f800860201be62fab31d6b169a64be4fd2c/packages/happy-providers/sources/vendors/codexAppServer/resolveCodexExecutable.ts) 和 [Happy Desktop 更新状态管理](https://github.com/slopus/happy-desktop/blob/ceb58ab1cb25f249df877544b60c84a118831b74/packages/happy-desktop-electron/sources/main/updater.ts)。Personal Agent 按每个厂商单独发现和更新。

### Windows 终端版

1. 从[发布页](https://github.com/Bai-qiyu/personal-agent/releases)下载 `personal-agent.exe`，放到固定目录。程序未签名，请核对发布页的 SHA256SUMS。单文件版已包含 Python 运行时。
2. 双击后选 **1** 新建群聊，按提示填写房间名、各客户端人数。DSH 默认 0，其他可用 CLI 默认一位，填 0 跳过，总人数 1 到 6。选 **2** 恢复旧房间，**3** 导入历史，**4** 检查环境与登录，**5** 管理 MCP。直接按回车可继续最近的房间。
3. 群聊中直接输入任务，所有成员自行分工。按空行回车可以点名、看历史和用量、停止任务、打开成果目录或返回首页。原有房间保留已加入的成员。
4. 聊天无需注册 MCP。需要外部客户端调用时，用菜单 5 注册。Windows EXE 会将服务副本保存到 %LOCALAPPDATA% 下的 Programs/PersonalAgent 版本目录，注册后可移走原下载文件。注册后重新打开客户端。可先问「请使用 personal-agent 列出房间」，新安装的列表应为空。

注册会新增或替换当前用户的同名 MCP 配置。客户端可以读写本机房间并启动计费任务，请仅连接可信客户端，保留工具调用确认。默认关闭跨项目历史访问。

也可以在 PowerShell 里运行

```powershell
.\personal-agent.exe --doctor
.\personal-agent.exe --room solo --agy 0
```

### Linux 和 WSL

下载 `personal-agent.pyz`，用 Python 3.10 或更高版本运行。以下最后一条按需执行，会注册到 Codex。换成 `--register agy` 可注册到 AGY。

```bash
python3 personal-agent.pyz --doctor
python3 personal-agent.pyz --register codex
```

从源码启动时用 `main.py` 替换 `personal-agent.pyz`。运行无需安装第三方 Python 包。完成注册后请保留程序的原始路径，重启客户端。

### 用自然语言协作

在 Codex 里输入

> 请用 personal-agent 创建 review 房间，只加一个 AGY。让它找出「所有人都等其他成员回复后再行动」可能导致的一个问题，收到回复后告诉我。

> 继续在 review 房间，让 AGY 根据上次的回答给出一个最小修复方案。

外部客户端不会自动加入房间。第一个例子需要已登录的 AGY。如果只有 Codex，可让客户端创建一个只有 codex-1 的房间。

### 直接打开终端房间

```bash
python3 personal-agent.pyz --room research
python3 personal-agent.pyz --room solo-codex --agy 0
python3 personal-agent.pyz --room solo-agy --codex 0
```

Windows 后续示例请将 `python3 main.py` 换为 `.\personal-agent.exe`。单文件版数据默认放在用户目录的 `.local/share/personal-agent`，源码版放在项目目录。可在启动前使用 PERSONAL_AGENT_HOME 指定独立的绝对路径。不同平台请使用各自的本地目录。

运行 `python3 main.py --menu` 或 `python3 personal-agent.pyz --menu` 也能进入交互菜单。

## AGY 登录排查

`--doctor` 验证程序能否启动。账号状态请在同一个系统里用 `agy login --status` 检查，未登录时先执行 `agy login`。MCP 后台无法交互完成授权。

如果终端已登录但房间提示认证失败，请检查终端和客户端是否使用同一网络环境。依赖代理时，在能登录的终端执行以下命令之一，然后重启客户端。没有代理时跳过。

```bash
python3 personal-agent.pyz --save-proxy
```

```powershell
.\personal-agent.exe --save-proxy
```

该操作只将当前环境里的 HTTP_PROXY、HTTPS_PROXY、ALL_PROXY、NO_PROXY 保存至数据目录下的 `.proxy.json`。已有环境变量优先。不接受带用户名或密码的地址。请勿上传该文件。删除后重启客户端即可取消。代理只解决网络差异，账号过期仍需登录。

## 开始聊天

同名房间自动恢复，换名字从零开始。不传 --room 进入 default。进入房间不会启动模型。每个房间同时只允许一个调度终端。普通问题直接输入，前缀 @成员名 后加一个空格可以点名。

```text
You > 比较两种解决思路，自己决定如何分工。
You > @codex-1 你上次的实验有哪些局限？
You > @agy-1 检查他的结论。
You > @all 合并成一份报告。
You > /exit
```

| 操作 | 效果 |
|---|---|
| 普通消息、@all | 通知全体。成员可自主分工、发消息、唤醒彼此 |
| @codex-1、@agy-1 | 只通知点名对象，消息对全房间可见 |
| /status、/history | 查看成员和统计、查看完整聊天 |
| /stop | 停止当前进程组并取消尚未投递的通知，保留消息和成果，回到输入状态 |
| /handoff codex-1 | 空闲时为指定成员整理近期任务和对话摘录，解绑旧会话。下次唤醒创建新会话，可用于厂商历史失效 |
| /exit 或 Ctrl+C | 如有工作先停止，再关闭房间。下次打开不会自动重跑 |

工作时可以直接打字并按回车。新消息立即入库，成员下次读板时收到，未读则在当前调用结束后唤醒。要立即中断请先 /stop。中断不会回滚文件修改，重新开始前可检查当前任务和文件。在管道中输入一行消息再关闭标准输入，会等待工作结束后退出。

## 订阅与接力

首页按 **6** 查看本机订阅额度。**7、8、9** 直接进入页面上方显示的房间，分别设置模型、管理公共记忆和交接任务。要操作其他房间，先按 **2** 选房。首页可用 `/resume` 打开列表。

房间内按空行或输入 `/` 后回车打开数字菜单，也可直接用 `/usage`、`/model`、`/memory`、`/handoff`。聊天输入框中的数字会当作普通消息发送。推荐先选 **8** 写入项目约定，再选 **7** 为各成员指定模型。成员独立保存模型和强度，同一厂商的不同成员仍可能共用同一个登录账号。

| 菜单 | 在群聊直接输入 | 效果 |
|---|---|---|
| 6 | `/quota`、`/quota on`、`/quota off` | 查看一次，或每五分钟刷新，退出房间后停止 |
| 7 | `/model codex-2 gpt-6-astra low` | 仅示例。也可手填模型 ID。用 `/model` 列出当前设置，`/model codex-2 default` 恢复 CLI 默认 |
| 8 | `/remember 交付中文 Markdown，保留原始数据` | 固定到公共记忆。`/memory` 查看，`/forget 1` 移除编号 1 |
| 9 | `/handoff codex-1 agy-1 复核计算结果并列出需要修正的地方` | 空闲时把公开上下文发给接手人并立即调用，可能使用订阅额度 |

Codex 读取本机 app-server 的账户窗口，AGY 调用内置 /usage。按 CLI 展示剩余比例和重置时间，不合并不同厂商的百分比。登录、网络或版本问题会显示未知。Claude Code 暂未验证只读额度来源。没有自动换号或自动重试任务。

成员模型设置优先于厂商级参数，省略强度采用 CLI 默认。Codex 优先读取当前 CLI 的 model/list，失败再标注为本地候选。AGY 读取 agy models，Claude 使用别名。最终权限以调用结果为准。更换模型保留会话 ID，下次调用由原生 CLI 尝试恢复。若模型不兼容，可用网页恢复上次设置或输入 `/undo codex-1`，也可显式执行 `/handoff codex-1` 重建会话。不会自动重试原任务。

公共记忆按房间保存，每次唤醒随提示提供，最多 30 条、每条 500 字、共 3000 字。适合固定目标和决策。删除后不再主动注入，已有会话、日志和导出副本仍可能留存。普通聊天不会自动写入固定记忆。

交接附首条用户消息、最近相关对话和任务摘要。接手人保留自己的原生会话，需要时补读公开历史。不会复制私有记录或自动接管文件写权限。请在下一步要求中指出重要文件、验收条件和禁止重复执行的动作。长任务先完成或停止，再检查任务认领和已产生的改动。

新版 MCP 增加 room_quota、room_memory、set_member_model、handoff。修改成员模型前请关闭该房间终端。handoff 返回 note_id，沿用 read_messages 查询。升级后请关闭旧终端，用新版重新注册并重启客户端。

额度解析与交接提示部分移植自 [Happy Agent](https://github.com/slopus/happy-agent/tree/d8ae6f800860201be62fab31d6b169a64be4fd2c)，版权及 MIT 声明见 LICENSE。

## 成员与限制

```bash
python3 main.py --room lab --codex 1 --agy 1 \
  --codex-effort low \
  --agy-effort low \
  --timeout 600 --max-turns 4
```

命令行和 MCP 建房默认 Codex、AGY 各一名，Claude Code 默认为 0。使用 `--codex 1 --agy 0 --claude 1` 创建 Codex 与 Claude Code 的双人房。人数设为 0 可关闭某厂商，合计 1 到 6 名。人数在建房时确定，重开沿用。网页、终端和 MCP 都可向已有房间追加成员。模型、强度和限制保存在房间内，重开可显式覆盖。缺省模型由 CLI 选择。agy models 列出模型，CODEX_BIN、AGY_BIN 和 CLAUDE_BIN 可指定可执行文件。每次从空闲转为工作开始计时，默认全队 600 秒，每人最多 4 次 CLI 调用，追加消息不重置限制。一次 CLI 调用可能包含多次推理与工具操作，费用按各 CLI 账号设置计算。

## 房间目录

rooms/房间名/board.db 存配置、成员原生会话 ID、任务、消息、已读进度和累计统计。board.md 是自动刷新快照，VS Code 可用 Ctrl+Shift+V 查看。logs/ 按成员追加原始输出和错误，workspace/ 存成员工作目录与 shared/。旧 runs/ 作为历史档案保留，新房间不会读取它。没有新的 Run 层级。

活跃秒数不含休眠。唤醒次数按首次调用后再次启动次数计。Token 采用最近一次完整的原生会话累计快照，交接时归档旧会话用量。Codex 缓存占比按缓存读取除以输入计算，AGY 按缓存读取除以缓存读取与输入之和估算。缺少上报的调用可能未计入，不能据此换算账单。

## 成员操作

源码版成员在自己的目录内通过 python3 board.py 调用。Windows 可执行版成员使用程序的 --board 入口。read 默认全量只读。read --ack 首次全量、随后返回新增笔记和有变化的任务并确认已读，read --new 预览未读，read --full 查看全量。write "内容" 发布笔记，wake 成员名 "消息" 定向投递。wait 订阅普通笔记，随后应结束当前调用。create "标题" 创建任务，claim ID 认领，done ID VERSION "结果" 提交，release ID VERSION 释放。成员退出释放未完成任务，任务接管后旧版本不能提交。

只用于可信的本地协作。不同房间的状态、工作目录和原生会话分别保存，但不会隔离操作系统、全局 CLI 设置和厂商账号。成员可写本房间目录，文件和日志可能含敏感内容。不要关闭 CLI 权限保护。

## 从脚本或其他 Agent 调用

关闭同一房间的交互终端后，从有命令执行权限的环境向标准输入发送一条消息。程序等到团队空闲再退出。标准输出含历史预览和进度，不能直接当成纯模型答案。

```bash
printf '%s\n' '@agy-1 检查上一份方案中最关键的假设。' | python3 main.py --room research
```

只传可信的单行指令。多行输入会被解析为多条命令。避免在同一房间内递归调用本程序，群内成员用 wake 协作。不要直接把聊天导出文件接到标准输入。需要历史背景时，先将脱敏后的摘要放入该房间的 workspace/shared/，再要求成员把它作为参考资料阅读。

## 从 Codex 或 AGY 直接协作

无需 Claude 账号。只给可信客户端注册。注册后，客户端可列出、读取同一数据目录里的所有房间，能创建房间、写入资料、启动使用账号额度的任务。建议保留工具调用确认。需要隔离时，给启动命令和终端设置同一个独立的 PERSONAL_AGENT_HOME。

如需手动配置，在项目根目录按需选择一个入口，重新打开对应客户端。使用单文件包时，把 main.py 换成 personal-agent.pyz。

```bash
codex mcp add personal-agent -- python3 "$PWD/main.py" --mcp
agy mcp add personal-agent -- python3 "$PWD/main.py" --mcp
```

如果 PATH 中的 codex 不可用，可用 python3 main.py --doctor 输出的可执行文件绝对路径替换命令中的 codex。移除入口可用 codex mcp remove personal-agent 或 agy mcp remove personal-agent。

在 Codex 里可以这样说

> 用 personal-agent 创建 review 房间，只加入一个 AGY（codex=0，agy=1）。把下段文字作为历史参考导入，点名 agy-1 阅读它，给出一个反例。等收到回复后转述给我。参考文字为「只要每轮所有成员都回复，就能避免文件冲突」。

- list_providers 返回本机程序名称及检测结果。read_messages 可查看已有成员。使用 add_member 指定 room 和下一个完整的 member 名，例如 dsh-1 或 codex-2。重复提交同名请求不会重复添加。
- list_rooms 和 create_room 用于查找或创建房间，默认各一名 Codex 和 AGY。外部客户端不会自动成为房间成员。
- import_history 只接收明确选定的 text，无法通过它读取本机路径。当前聊天不会自动同步。
- send_message 的 target 可填已有成员的完整名称或 all。返回 note_id 表示消息已入板。客户端用 read_messages 的 after 传入该编号，之后沿用返回的 after，每页最多 50 条。等待时适当间隔，检查成员回复或系统错误。客户端需要主动查询结果。
- 已打开的终端会接收消息。没有终端时按需启动后台调度器，空闲后退出。工作期间可以继续通过 MCP 发消息，完成后可在终端重开房间。关闭 MCP 客户端不会取消已启动的工作。请用新版重新打开旧终端。

## 历史访问

RC10 起支持直接交接，无需创建房间（RC9 发行包仅支持原有的查找、搜索和导入）。升级到新版服务时，已配置的 `--with-sessions` 也将开放直接读取正文的能力。

默认 MCP 只有房间工具和选定文本导入。如需额外的六个会话工具，在网页「连接 MCP」中勾选「允许跨项目读取本机历史」，复制并合并配置，或在命令行注册时末尾加上 `--with-sessions`。重启目标客户端生效。勾选只更改待复制的配置。此选项允许客户端跨项目查找、读取和导入以下本地历史，范围不受 PERSONAL_AGENT_HOME 限制。请保留逐次工具确认，仅在可信客户端启用。撤销时移除该参数并重启。已复制到房间的文件会保留。

| 来源 | 标识前缀 | 本地记录 |
|---|---|---|
| Codex | codex | ~/.codex/sessions 下的 rollout JSONL，支持 CODEX_HOME |
| Claude Code | claude | ~/.claude/projects 下的会话 JSONL，支持 CLAUDE_CONFIG_DIR |
| Antigravity CLI | agy | ~/.gemini/antigravity-cli/brain 下的 transcript.jsonl |
| Antigravity IDE | agy-ide | ~/.gemini/antigravity/brain 下的 transcript.jsonl |

### 不建房间直接接手

在目标 Agent 的原生窗口中分两次请求：

> 用 personal-agent 的 list_project_sessions 查找当前项目目录下最近的 Codex 会话。先列出候选，等我选择。找不到时再用 search_sessions 搜索关键词。

> 对我选的那条调用 get_handoff，需要时用 read_session 补读。按目标、关键决定、已完成、验证结果、阻塞和下一步整理。区分已验证的事实和前一个助手的说法，先不要执行操作。

- `list_project_sessions(project, provider?, offset?)` 使用绝对目录，包含子目录。cwd 表示日志的工作目录匹配，AGY 的 path_mention 只说明可见文本提到了路径，可能误匹配。缺少目录信息时可能漏检。每页检查 25 个文件，直到 next_offset 为空。
- `get_handoff(session)` 返回首个与最近用户请求、最近答复及最近六条消息的去重摘录。每条最多保留首尾共 1400 字。unanswered 表示最后一次请求之后未找到可见回复。接手的模型根据摘录整理摘要，服务不额外调用模型。
- `read_session(session, offset?, limit?)` 每页最多 4 段，每段 3000 字符。offset 为从零开始的分段位置，沿用 next_offset，可从交接摘录的 offset 开始查原文。index 是消息编号。仅接受来源和完整 UUID。
- 读取不会改写原厂商会话、创建房间、导入历史或唤醒其他成员。结果会进入调用客户端，可能传给厂商。仅搜索 MCP 服务所在系统的历史，Windows 与 WSL 分开。工具执行过程和私有推理字段不会随正文返回，粘贴的资料请自行检查。

### 导入房间

可以分两次对客户端说

> 用 personal-agent 搜索 AGY CLI 中含「协作协议」的会话。按本地时间列出候选，等我选择。

> 把第二条导入 review 房间，点名 agy-1 参考该文件列出三个未解决的问题，再把回复给我。

- `list_sessions` 和 `search_sessions` 可用 provider 限定来源。搜索按 query 匹配对话正文。每次检查最近排序的 25 个文件，返回标识和 UTC 修改时间，不返回正文。按 next_offset 继续，直到为 null。skipped 是搜索时读取失败的文件数。命中信息和会话 ID 对调用客户端可见。
- `import_session` 需要 room 和完整 session 标识。可在房间内手动输入 `/import agy:完整UUID`。历史是静态副本，成员读取后可能把内容发送给模型。工具无法判断你是否亲自选定，请核对来源、目标和权限再批准。
- Claude Code 仅提取普通用户与助手文本，跳过工具和思考块。AGY 提取用户请求与模型回复，跳过独立元数据、工具事件和思考字段。记录可能截断或只含部分对话。不会自动脱敏用户贴入的文本。Claude Code 解析仅经模拟样本测试。不支持 Claude 网页版数据包。Claude Code 成员适配处于实验阶段，仅用模拟 CLI 验证，真实账号和工具权限需自行检查，暂无用量统计。

## 导入历史

在房间中输入 /import 文件路径，或在房间关闭时执行以下命令。请先筛选敏感内容。

```bash
python3 main.py --room review --import-history ./discussion.md
python3 main.py --room review --import-history codex:完整会话ID
```

支持 UTF-8 的 Markdown、TXT 和 JSONL。旧项目可选 runs/目录名/board.md。Codex 会话从 CODEX_HOME 或 ~/.codex 下的 sessions 查找，只取 event_msg 中的用户消息和最终回复，跳过工具、推理和中间进度。用户消息本身可能包含粘贴的代码和环境信息。也支持 role 和 content 为文本的用户及助手记录，以及 AGY 流式 JSONL 的 result.response（仅回复）。不解析 AGY 私有会话数据库。

每份提取后最多 2 MiB。文件保存在房间 workspace/shared/history-*.md，内容相同只存一次。导入仅在看板登记路径，不唤醒成员。后续成员有权读取共享资料，读取时内容可能发给对应模型。可发「@agy-1 请阅读刚导入的历史资料，列出还没解决的问题」。导入不会恢复厂商原生上下文。

## 离线验证与打包

```bash
python3 smoke.py
python3 build.py
python3 smoke.py dist/personal-agent.pyz
(cd dist && sha256sum -c SHA256SUMS)
```

smoke.py 在临时目录用模拟 CLI 测试群聊、点名、重开、历史搜索与过滤、权限开关及 MCP 消息投递，不调用模型。构建脚本只打包列出的源码和说明文件。源代码包解压后可作为独立仓库；发布附件使用 dist 下的单文件和校验文件。不要直接上传开发目录。反馈问题时请删除个人路径、会话 ID、命令输出和模型输入。

Windows 可执行文件在原生 Windows 环境构建，仅打包需要 PyInstaller。使用单独的虚拟环境，在 PowerShell 中运行

```powershell
python -m pip install pyinstaller==6.22.3
python -m PyInstaller --onefile --console --name personal-agent --add-data "LICENSE;." --add-data "ui.html;." main.py
python -m PyInstaller --onefile --windowed --name personal-agent-web --add-data "LICENSE;." --add-data "ui.html;." main.py
python web_smoke.py dist/personal-agent-web.exe
python smoke.py dist/personal-agent.exe
```
