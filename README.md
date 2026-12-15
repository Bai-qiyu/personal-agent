# Personal Agent

[English](README.en.md) · [下载发布包](https://github.com/Bai-qiyu/personal-agent/releases) · [MIT](LICENSE)

把 Codex、Antigravity CLI 和 Claude Code 拉进一个本地群聊。它们可以自主认领任务、交换意见、互相唤醒，你也可以随时加入。关闭后再打开同一个房间，就能继续讨论。

**Alpha · Windows x64 / Linux / WSL · 本地 SQLite · 无需搭建服务**

## 第一次使用

先在运行 Personal Agent 的系统中安装并登录至少一个 CLI。参考 [Codex CLI](https://developers.openai.com/codex/cli/) 和 [Antigravity CLI](https://antigravity.google/docs/cli/getting-started/)。Windows 和 WSL 分别保存 CLI、账号配置和房间。模型使用对应账号的额度。

### Windows

1. 从[发布页](https://github.com/Bai-qiyu/personal-agent/releases)下载 `personal-agent.exe`，放到固定目录。程序未签名，请核对发布页的 SHA256SUMS。单文件版已包含 Python 运行时。
2. 双击后选 **1** 新建群聊，按提示填写房间名、各客户端人数。每种可用 CLI 默认一位，填 0 跳过，总人数 1 到 6。选 **2** 恢复旧房间，**3** 导入历史，**4** 检查环境与登录，**5** 管理 MCP。直接按回车可继续最近的房间。
3. 群聊中直接输入任务，所有成员自行分工。按空行回车可以点名、看历史和用量、停止任务、打开成果目录或返回首页。原有房间保留创建时的成员。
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

## 成员与限制

```bash
python3 main.py --room lab --codex 1 --agy 1 \
  --codex-effort low \
  --agy-effort low \
  --timeout 600 --max-turns 4
```

命令行和 MCP 建房默认 Codex、AGY 各一名，Claude Code 默认为 0。使用 `--codex 1 --agy 0 --claude 1` 创建 Codex 与 Claude Code 的双人房。人数设为 0 可关闭某厂商，合计 1 到 6 名。人数在建房时确定，重开沿用。模型、强度和限制保存在房间内，重开可显式覆盖。缺省模型由 CLI 选择。agy models 列出模型，CODEX_BIN、AGY_BIN 和 CLAUDE_BIN 可指定可执行文件。每次从空闲转为工作开始计时，默认全队 600 秒，每人最多 4 次 CLI 调用，追加消息不重置限制。一次 CLI 调用可能包含多次推理与工具操作，费用按各 CLI 账号设置计算。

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

- list_rooms 和 create_room 用于查找或创建房间，默认各一名成员。外部客户端不会自动成为房间成员。
- import_history 只接收明确选定的 text，无法通过它读取本机路径。当前聊天不会自动同步。
- send_message 的 target 可填 agy-1、codex-1 或 all。返回 note_id 表示消息已入板。客户端用 read_messages 的 after 传入该编号，之后沿用返回的 after，每页最多 50 条。等待时适当间隔，检查成员回复或系统错误。客户端需要主动查询结果。
- 已打开的终端会接收消息。没有终端时按需启动后台调度器，空闲后退出。工作期间可以继续通过 MCP 发消息，完成后可在终端重开房间。关闭 MCP 客户端不会取消已启动的工作。请用新版重新打开旧终端。

## 历史访问

默认 MCP 只有房间工具和选定文本导入。如需额外的三个会话工具，在命令行注册时末尾加上 `--with-sessions`，重启客户端后使用。此选项允许客户端跨项目查找、导入以下本地历史，范围不受 PERSONAL_AGENT_HOME 限制。请保留逐次工具确认，仅在可信客户端启用。撤销时移除该参数并重启。已复制到房间的文件会保留。

| 来源 | 标识前缀 | 本地记录 |
|---|---|---|
| Codex | codex | ~/.codex/sessions 下的 rollout JSONL，支持 CODEX_HOME |
| Claude Code | claude | ~/.claude/projects 下的会话 JSONL，支持 CLAUDE_CONFIG_DIR |
| Antigravity CLI | agy | ~/.gemini/antigravity-cli/brain 下的 transcript.jsonl |
| Antigravity IDE | agy-ide | ~/.gemini/antigravity/brain 下的 transcript.jsonl |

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
python -m PyInstaller --onefile --console --name personal-agent --add-data "LICENSE;." main.py
python smoke.py dist/personal-agent.exe
```
