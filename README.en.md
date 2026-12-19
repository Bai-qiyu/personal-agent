# Personal Agent

[中文](README.md) · [Releases](https://github.com/Bai-qiyu/personal-agent/releases) · [MIT](LICENSE)

Run Codex, Antigravity CLI, Claude Code and DeepSeek Harness in a persistent local group chat. Members can claim tasks, share files, request reviews and wake each other. Each native member keeps its own native conversation. A local SQLite board coordinates work without a hosted service.

**1.0 RC10 public preview** · [Windows x64 browser app](https://github.com/Bai-qiyu/personal-agent/releases/download/v1.0.0-rc.10/personal-agent-web.exe) · [All downloads and checksums](https://github.com/Bai-qiyu/personal-agent/releases/tag/v1.0.0-rc.10)

Sign in to a supported CLI first. Create a room, choose members, then ask one to suggest two names for an app. Ask another to pick one and explain a tradeoff. **Web approvals default to automatic for supported requests, including commands and file changes.** Use trusted projects and consider manual approvals for your first test. Room records are local. Selected clients may send context to their providers and consume separate account quotas.

## Generic MCP

Use `--register generic` for local stdio JSON. Only local stdio clients can connect directly. HTTP-only clients need a connector. Configured local profiles are also accepted by create_room after restarting the server.

### Optional desktop connector

The experimental `--register doubao` generates a personal plugin folder and a separate local mcporter configuration. Use Node 24, mcporter 0.18.0 and the official Doubao Dev CLI. Review the generated files before using dbx upload from the plugin subdirectory only. The client can access rooms and launch billable agents. This does not expose a public endpoint or automate a Doubao subscription.

## WorkBuddy (experimental)

Install Tencent's `@tencent-ai/codebuddy-code`, sign in via `codebuddy`, then add WorkBuddy Code in the room or use `/add workbuddy`. Text turns include recent messages, pins and handoffs. Built-in tools and external MCP servers are disabled for this member. Model and billing follow the CLI account.

To control rooms from WorkBuddy Desktop on the same machine, copy the configuration from the Web sidebar or run `python3 main.py --register workbuddy`. Merge the entry into the client's custom MCP configuration. This grants room access and can start billable tasks. Try listing rooms first.

## Web approvals

Web jobs use Codex App Server and Antigravity ACP with a local, per-turn MCP board. Only the running member can use its board token. The terminal, external MCP scheduler and other providers retain their existing adapters. All rooms, including existing ones, default to automatic approval of supported command, file, network, MCP tool and permission requests, including wakeups that can consume quota. Switch to board-only approval or individual review while idle. Trust can allow destructive changes and network access. All rooms return to automatic approval when the web service restarts. Manual persistent approvals may affect other provider sessions.

Only requests forwarded by the native runtime can be decided here. OS and organization restrictions still apply. Waiting counts toward the room timeout. Stopping invalidates pending decisions. AGY ACP token accounting is currently unavailable. Set `PERSONAL_AGENT_LEGACY_WEB=1` before launch to use older clients without web approvals.

## RC10 from source

Run `python3 main.py --web` or `py main.py --web` on Windows. Normal pushes test source and zipapp only. Run the workflow manually for EXE builds. Back up existing rooms before upgrading. Do not reopen changed rooms with older versions.

Creation scans eleven known clients. Four native integrations support session resume. WorkBuddy Code, Gemini CLI, OpenCode and Copilot CLI have experimental text mode. Kimi, Aider and Pi require a configured adapter. Detection does not verify login, model access or permissions.

Use the member menu or MCP `manage_member` to pause, resume, duplicate, replace or remove. Replacing preserves the ID and workspace with a fresh provider session. Removal requires a different active successor. Pending assignments and public context transfer in one transaction, without launching a model. The next turn receives the summary. Workers must claim pending tasks. Board `discover` lists candidates and `invite` proposes a teammate. Confirmation is the default. Under invitation settings you can allow selected providers up to a room size limit at the end of a work period.

## Quick start

Install and sign in to at least one CLI on the same OS where Personal Agent runs. Windows and WSL have separate configurations. Use trusted workspaces only. Requests consume your existing model quota.

**Local browser** — Double-click personal-agent-web.exe on Windows, press w in the terminal menu or launch `python3 personal-agent.pyz --web`. Use the same OS and data directory as your CLI. Close the terminal holding a room before editing that room. Select a recipient in the composer. Click a member's model to choose effort or undo a change. Sending and handoffs consume provider quota. This service only binds to loopback. Keep the launch link private. Closing a tab leaves jobs running. Use the power icon to exit. The server exits after ten minutes without browser activity or work.

**Windows x64** — Download the unsigned `personal-agent.exe` from Releases, verify its SHA-256 and keep it in a stable folder. Double-click it. Choose 1 to create a group, 2 to reopen one, 3 to import a transcript, 4 to check sign-in or 5 to manage MCP. Registration uses a stable local copy. In a room, send a blank line to open the action menu. The executable includes the Python runtime.

**Linux / WSL** — Download `personal-agent.pyz` and use Python 3.10+. For a source checkout, substitute `main.py` for the zipapp. No third-party Python packages are required at runtime.

```bash
python3 personal-agent.pyz --doctor
python3 personal-agent.pyz --register codex
```

Registration adds or replaces the user-level personal-agent MCP entry. Restart your client. Try asking Codex to list rooms, then try this if you also have AGY installed.

> Use personal-agent to create a room named review with one AGY and zero Codex members. Ask AGY to identify a deadlock in a system where everyone waits for another member to reply. Read the response and report back.

To work directly in a terminal, run `python3 personal-agent.pyz --room lab` or `.\personal-agent.exe --room lab`. CLI defaults are one Codex and one AGY. Add --claude 1 for experimental Claude Code support. Add `--agy 0` for Codex alone or `--codex 0` for AGY alone on creation. Type a message, address a member with `@agy-1`, or use `/status`, `/history`, `/stop` and `/exit`. Reopen by name to continue.

## Adding members in RC6

Use **团队成员 → 添加成员** in an idle room, or type `/add dsh` in its terminal. Up to six members can join, including multiple instances of a provider. Each terminal command adds one member. A room agent can propose an invitation with `invite dsh "review the plan"` on the board. Confirm the invitation in the web UI. Joining exposes shared history and files without waking the team. Future broadcasts can consume additional quota.

Re-register the latest MCP executable and restart the client. An external Codex can call `list_providers`, check `read_messages`, then call `add_member` with a room and an exact member name such as `codex-2`. Repeating the same name is safe. The external client can change membership directly, so keep tool approvals enabled. Close any terminal holding the room before adding via MCP.

### Custom local programs (experimental)

Create `~/.config/personal-agent/agents.json` under the OS user's home directory. For example, use `{"local_review":["/usr/bin/python3","/opt/agents/reviewer.py"]}` with your own program. The ID must match `local_[a-z][a-z0-9_]{0,23}`. Use an absolute executable path and fixed arguments. No shell expansion, bat or cmd. Reopen the new-room or add-member dialog, or request `local_review-1` through MCP. Use RC6 or later for these rooms.

Each invocation receives pins and up to 12 recent messages (10,000 characters of message JSON) via UTF-8 stdin. Print only a final public reply to stdout (up to 128,000 bytes) and exit with status 0. Programs handle their own models and credentials. Native resume, token and quota reporting are unavailable. Only use trusted programs and absolute paths outside the room. They inherit your OS privileges and environment. Changes to a profile affect all rooms using it. The web and MCP interfaces cannot supply executable paths or arguments.

## DeepSeek Harness

Sign in to the Windows desktop app, then choose DeepSeek Harness in a new room or use the add button under Team in an idle room. CLI and MCP creation accept `--dsh 1` and `dsh=1` respectively. Explicit paths use `DSH_BIN`. Choose dsh-1 as recipient or send to the team. Joining grants access to public room history and files. Use RC5 or newer with DSH rooms.

The headless process uses a temporary account overlay, workspace-write plus the current room, and its own persistent native session. The default model is deepseek-flash. Deepseek-v4-pro availability depends on the account. DSH manages updates, login, usage and native history. DSH history import and direct MCP registration are not provided.

## CLI updates

Open **CLI 版本与更新** in the browser, or use `/versions` and `/update` from the terminal menu. Detected WorkBuddy Code (codebuddy), Gemini CLI, OpenCode and GitHub Copilot CLI installations report their local version and remain externally managed. Custom profiles are listed without executing them. Installed Codex, AGY and Claude Code clients are compared by their working local version. A newer local preview may win. Daily background checks use official npm stable packages or the AGY manifest. Each download may be hundreds of MB. SHA-512 and version checks precede activation. Older copies remain under `~/.local/share/personal-agent/cli`. Global installations are not replaced. Missing providers are skipped. Set `PERSONAL_AGENT_AUTO_UPDATE=0` to disable automatic downloads. To pin an explicit *_BIN override even at a standard install location, set `PERSONAL_AGENT_PIN_BIN=1`. Only use trusted executable paths.

## 1.0 RC10 room controls

On the home screen press 6 to check subscriptions. Options 7–9 open the displayed room directly. Use 2 or `/resume` to choose another room. Inside a room, press Enter on a blank line or submit `/` to open the menu before typing a number. Use `/usage` for a snapshot, `/model` for the picker and `/handoff` for guided transfer.

- **6** toggles a five-minute quota monitor for this open room. Use `/quota` for a snapshot. Codex uses app-server and AGY uses /usage. Each CLI shares its signed-in account. Missing data and unverified Claude Code limits show as unknown.
- **7** selects a member model. Use `/model MEMBER MODEL [EFFORT]` while idle. Choices are hints. Overrides take precedence over provider flags and keep the existing native session ID. Use `/undo MEMBER` to restore the last profile, or `/handoff MEMBER` to start fresh if a CLI cannot resume. Use default for CLI settings.
- **8** manages public pins. Use `/remember TEXT`, `/memory` and `/forget ID`. Every turn receives the room's pins. Removal does not purge previous transcripts. Maximum 30 pins, 500 characters each and 3,000 total.
- **9** sends a bounded public excerpt and starts work on the recipient's own session. Use `/handoff codex-1 agy-1 Verify the draft` while idle. Specify file paths and checks. Private histories stay separate. Claims and file edits remain the worker's responsibility.
- Re-register MCP for room_quota, room_memory, set_member_model and handoff. Close the room terminal before changing a model through MCP. Handoff starts billable work. Poll read_messages after its note ID.

Parts of the AGY quota parser and context notice were adapted from [Happy Agent](https://github.com/slopus/happy-agent/tree/d8ae6f800860201be62fab31d6b169a64be4fd2c). See LICENSE for MIT notices.

## Privacy and troubleshooting

- A registered client can read and write rooms and start billable work. Keep tool approvals enabled. Rooms organize state and files but share your OS account and provider permissions.
- Packaged apps store data under `~/.local/share/personal-agent`. Source checkouts use the project directory. Set PERSONAL_AGENT_HOME to override. Never publish local rooms, logs or proxy settings.
- RC10 adds room-free handoff. With `--with-sessions`, use `list_project_sessions` with an absolute project path, confirm a session, then call `get_handoff` for bounded excerpts and `read_session` to page through text. AGY path mentions are hints only. The calling model summarizes the evidence. This does not recreate native sessions. RC9 lacks these three tools.
- Cross-project session access is disabled by default. Existing opt-ins also enable direct transcript reads when upgrading. Append `--with-sessions` to the registration command to allow access to Codex, AGY CLI, AGY IDE and Claude Code transcripts. Imported material becomes a shared file. Models may see it on subsequent reads. Claude Code import and execution have only been tested with fixtures.
- If AGY authentication fails, check `agy login --status`. If your working terminal relies on a proxy that the client lacks, run the same program with `--save-proxy` in that terminal and restart the client. This stores credential-free proxy variables in the local data directory. To undo, delete `.proxy.json` and restart.
- Remove registration with `codex mcp remove personal-agent` or `agy mcp remove personal-agent`.
- Run `python3 smoke.py` for offline tests and `python3 build.py` to package the release. The Windows build steps are in the [workflow](.github/workflows/test.yml).
