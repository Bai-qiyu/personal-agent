# Personal Agent

[中文](README.md) · [Releases](https://github.com/Bai-qiyu/personal-agent/releases) · [MIT](LICENSE)

Run Codex and Antigravity CLI in a persistent local group chat. Members can claim tasks, share files, request reviews and wake each other. Each member keeps its own native conversation. A local SQLite board coordinates work without a hosted service.

## Quick start

Install and sign in to at least one CLI on the same OS where Personal Agent runs. Windows and WSL have separate configurations. Use trusted workspaces only. Requests consume your existing model quota.

**Windows x64** — Download the unsigned `personal-agent.exe` from Releases, verify its SHA-256 and keep it in a stable folder. Double-click it. Choose 1 to create a group, 2 to reopen one, 3 to import a transcript, 4 to check sign-in or 5 to manage MCP. Registration uses a stable local copy. In a room, send a blank line to open the action menu. The executable includes the Python runtime.

**Linux / WSL** — Download `personal-agent.pyz` and use Python 3.10+. For a source checkout, substitute `main.py` for the zipapp. No third-party Python packages are required at runtime.

```bash
python3 personal-agent.pyz --doctor
python3 personal-agent.pyz --register codex
```

Registration adds or replaces the user-level personal-agent MCP entry. Restart your client. Try asking Codex to list rooms, then try this if you also have AGY installed.

> Use personal-agent to create a room named review with one AGY and zero Codex members. Ask AGY to identify a deadlock in a system where everyone waits for another member to reply. Read the response and report back.

To work directly in a terminal, run `python3 personal-agent.pyz --room lab` or `.\personal-agent.exe --room lab`. CLI defaults are one Codex and one AGY. Add --claude 1 for experimental Claude Code support. Add `--agy 0` for Codex alone or `--codex 0` for AGY alone on creation. Type a message, address a member with `@agy-1`, or use `/status`, `/history`, `/stop` and `/exit`. Reopen by name to continue.

## Privacy and troubleshooting

- A registered client can read and write rooms and start billable work. Keep tool approvals enabled. Rooms organize state and files but share your OS account and provider permissions.
- Packaged apps store data under `~/.local/share/personal-agent`. Source checkouts use the project directory. Set PERSONAL_AGENT_HOME to override. Never publish local rooms, logs or proxy settings.
- Cross-project session search and import are disabled by default. Append `--with-sessions` to the registration command to allow access to Codex, AGY CLI, AGY IDE and Claude Code transcripts. Imported material becomes a shared file. Models may see it on subsequent reads. Claude Code import and execution have only been tested with fixtures.
- If AGY authentication fails, check `agy login --status`. If your working terminal relies on a proxy that the client lacks, run the same program with `--save-proxy` in that terminal and restart the client. This stores credential-free proxy variables in the local data directory. To undo, delete `.proxy.json` and restart.
- Remove registration with `codex mcp remove personal-agent` or `agy mcp remove personal-agent`.
- Run `python3 smoke.py` for offline tests and `python3 build.py` to package the release. The Windows build steps are in the [workflow](.github/workflows/test.yml).
