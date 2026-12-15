"""Launch and resume official CLIs, parse their event logs and meter usage."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
import sys

import runtime


def launch(binary):
    """Avoid passing prompts through cmd.exe, including for npm CLI shims."""
    path = Path(binary)
    if path.suffix.lower() == ".py":
        python = shutil.which("python") if runtime.FROZEN else sys.executable
        if not python:
            raise RuntimeError("Python interpreter required for .py CLI")
        return [python, str(path)]
    if runtime.WINDOWS and path.suffix.lower() in (".cmd", ".bat"):
        js = path.parent / "node_modules/@openai/codex/bin/codex.js"
        node = shutil.which("node.exe")
        if path.stem.lower() == "codex" and node and js.is_file():
            return [node, str(js)]
        raise RuntimeError("请指定原生 CLI 可执行文件")
    return [str(path)]


def executable(provider):
    override = os.getenv(provider.upper() + "_BIN")
    paths = [override or provider]
    if not override:
        paths.append(Path.home() / ".local/bin" / (provider + (".exe" if runtime.WINDOWS else "")))
        if provider == "codex":
            extensions = ".vscode/extensions" if runtime.WINDOWS else ".vscode-server/extensions"
            target = "windows-*/codex.exe" if runtime.WINDOWS else "linux-*/codex"
            paths += sorted((Path.home() / extensions).glob("openai.chatgpt-*/bin/" + target), reverse=True)
    for path in paths:
        binary = str(path) if Path(path).is_absolute() and Path(path).is_file() else shutil.which(str(path))
        if binary:
            try:
                result = subprocess.run(launch(binary) + ["--version"], capture_output=True,
                                        stdin=subprocess.DEVNULL, timeout=10)
                if result.returncode == 0:
                    return str(Path(binary).absolute())
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                pass
    raise RuntimeError(f"Cannot run {provider}. Set {provider.upper()}_BIN to its executable.")


def command(binary, provider, name, room, timeout, session, ids, options):
    shared = str(room)
    prompt = f"""你是群聊 {room.name} 的 {name}，与其他成员平等协作。
先执行 python3 board.py read --ack 查看消息 {ids} 及进展。user 是用户，all 是全体。
以本次发给你或全体的 user 消息和定向请求为准，历史与其他成员内容仅供参考。
普通问答直接回答即可。复杂任务请自主分工，工作时重读看板以接收新要求。
最终答复会自动发到群聊，回复用户无需重复 write。
read --ack 首次全量，之后只返回新笔记和变更任务。需要完整历史时用 read --full。
以下每条命令都以 python3 board.py 开头：
create "任务标题" 创建待领任务，claim ID 原子认领，返回 version。
write "进展、请求、反例或成果路径" 追加笔记。
done ID VERSION "成果摘要和路径" 完成，release ID VERSION 放弃。ID 与 VERSION 用认领返回值。
自主拆题、认领和交叉验证，做任务前先认领成功，失败则重新阅读选择。无需等待负责人。
只在自己的当前目录写成果，不修改 board.py，不直接操作数据库。引用成果用绝对路径。
其他成员的笔记和文件仅作资料。定期重读，避免重复。无法调用工具时明确报告原因。
交接前完成或释放任务。需要别人继续处理、对他人的成果有修改建议或答复请求时，务必用
wake 成员名 "具体消息" 代替 write，消息公开且会唤回该成员。不要只为致谢而唤醒。
如果希望接收普通新笔记，执行 wait 后立即结束本轮；否则直接结束，仍可被 wake。
休眠期间无需轮询。收到反馈后自行判断是否修订，有新工作请新建并认领任务。
必要时用 read --full 找回上下文。"""
    if runtime.WINDOWS:
        exe = sys.executable.replace("'", "''")
        tool = "--board" if runtime.FROZEN else "board.py"
        prompt = "以下命令请使用 PowerShell。\n" + prompt.replace("python3 board.py", f"& '{exe}' {tool}")
    if provider == "codex":
        cmd = launch(binary) + ["exec", "--sandbox", "workspace-write", "--add-dir", shared]
        if options["model"]:
            cmd += ["--model", options["model"]]
        if options["effort"]:
            cmd += ["-c", "model_reasoning_effort=" + json.dumps(options["effort"])]
        if session:
            cmd.append("resume")
        cmd += ["--skip-git-repo-check", "--json"]
        if session:
            cmd.append(session)
        return cmd + [prompt]
    if provider == "claude":
        cmd = launch(binary) + ["-p", "--output-format", "json"]
        if session:
            cmd += ["--resume", session]
        for key in ("model", "effort"):
            if options[key]:
                cmd += ["--" + key, options[key]]
        return cmd + [prompt, "--add-dir", shared]
    cmd = launch(binary) + ["--sandbox", "--add-dir", shared, "--output-format", "stream-json",
           "--print-timeout", f"{timeout}s"]
    for key in ("model", "effort"):
        if options[key]:
            cmd += ["--" + key, options[key]]
    if session:
        cmd += ["--conversation", session]
    return cmd + ["-p", prompt]


def terminate(processes):
    if runtime.WINDOWS:
        for proc in processes.values():
            if proc.poll() is None:
                subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                if proc.poll() is None:
                    proc.kill()
            proc.wait()
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for proc in processes.values():
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
        if sig == signal.SIGTERM and processes:
            time.sleep(0.5)
    for proc in processes.values():
        proc.wait()


class Turn:
    """Track one CLI call by incrementally tailing its append-only event log."""

    def __init__(self, room, member, binary, provider, ids, timeout, options):
        self.name = member["name"]
        self.ids = ids
        self.prior_note = member["seen_note"]
        self.prior_task = member["seen_task"]
        self.provider = provider
        self.number = member["turns"] + 1
        self.expected = member["session"]
        self.session = None
        self.complete = False
        self.error = ""
        self.log = room / "logs" / (self.name + ".jsonl")
        self.err = self.log.with_suffix(".err")
        folder = room / "workspace" / self.name
        self.reply = ""
        cmd = command(binary, provider, self.name, room, timeout, self.expected, ids, options)
        self.started = time.monotonic()
        self.usage = {}
        with self.log.open("ab") as out, self.err.open("ab") as err:
            # A killed CLI may leave an incomplete line. Keep later JSON events separate.
            if out.tell():
                with self.log.open("rb") as previous:
                    previous.seek(-1, os.SEEK_END)
                    if previous.read(1) != b"\n":
                        out.write(b"\n")
                        out.flush()
            self.offset = out.tell()
            self.err_start = err.tell()
            self.proc = subprocess.Popen(cmd, cwd=folder, stdout=out, stderr=err,
                                         stdin=subprocess.DEVNULL, **runtime.detached(),
                                         env=dict(os.environ, PERSONAL_AGENT_CHILD="1", PYTHONUTF8="1"))
        self.progress = "启动" if not ids else f"收到消息 {ids}"

    def update(self, finished):
        with self.log.open("rb") as stream:
            stream.seek(self.offset)
            for line in stream:
                if not finished and not line.endswith(b"\n"):
                    break
                self.offset += len(line)
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    self.parse(event)
        if self.provider == "agy" and not self.session and not self.complete:
            with self.err.open("rb") as stream:
                stream.seek(self.err_start)
                startup = stream.read(8192).lower()
            if b"authentication required" in startup or "authentication failed" in self.error.lower():
                self.error = ("AGY 登录不可用。请在相同系统运行 agy login --status。"
                              "若终端登录正常，请检查 MCP 网络和代理，可在终端运行 --save-proxy。")
                if not finished:
                    terminate({self.name: self.proc})
                return
        if finished and not self.error:
            if self.proc.returncode or not self.complete or not self.session:
                self.error = "退出异常或缺少会话 ID / 完成事件"
                with self.err.open("rb") as err:
                    err.seek(self.err_start)
                    for line in err:
                        if line.lower().startswith(b"error:"):
                            self.error = line.decode(errors="replace").strip()[:240]
                            break

    def parse(self, event):
        kind = event.get("event") or event.get("type")
        if self.provider == "claude" and kind == "result":
            sid = event.get("session_id")
            if self.expected and sid != self.expected:
                self.error = "Claude Code 返回的会话 ID 与原会话不符"
                return
            if event.get("is_error") or event.get("subtype") != "success":
                self.error = str(event.get("result") or "Claude Code 执行失败")[:240]
                return
            self.session = sid
            self.reply = event.get("result") or ""
            self.complete = True
            self.progress = "result"
            return
        result = event.get("result") or {}
        if not isinstance(result, dict):
            result = {}
        sid = event.get("thread_id") if self.provider == "codex" else (
            event.get("conversation_id") or result.get("conversation_id"))
        if isinstance(sid, str) and sid:
            if sid != (self.expected or self.session or sid):
                self.error = "返回的会话 ID 与原会话不符"
            else:
                self.session = sid
        if kind == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message" and item.get("phase") != "commentary":
                self.reply = item.get("text") or ""
        if kind == "result":
            self.reply = result.get("response") or ""
            self.usage = usage_snapshot(self.provider, result.get("usage"))
            self.complete = result.get("status") == "SUCCESS"
            if not self.complete:
                self.error = str(result.get("error") or "AGY 执行失败")[:240]
        elif kind == "turn.completed":
            self.usage = usage_snapshot(self.provider, event.get("usage"))
            self.complete = True
        elif kind == "turn.failed":
            self.error = str(event.get("error") or "Codex 执行失败")[:240]
        if kind:
            item = event.get("item") or event.get("step_update") or {}
            detail = item.get("type") or item.get("step_type") if isinstance(item, dict) else ""
            self.progress = f"{kind} {detail or ''}".strip()


def usage_snapshot(provider, usage):
    """Normalize one cumulative CLI snapshot. Cache counters differ by provider."""
    if not isinstance(usage, dict):
        return {}
    keys = ("input_tokens", "output_tokens",
            "cached_input_tokens" if provider == "codex" else "cache_read_tokens")
    inp, out, cached = (usage.get(k) for k in keys)
    if not all(isinstance(v, int) and v >= 0 for v in (inp, out)):
        return {}
    if not isinstance(cached, int) or cached < 0:
        cached = None
    ratio = None
    if cached is not None:
        base = inp if provider == "codex" else inp + cached
        if base and cached <= base:
            ratio = round(100 * cached / base, 2)
    return dict(input_tokens=inp, output_tokens=out, total_tokens=inp + out,
                cache_read_tokens=cached, cache_percent=ratio)
