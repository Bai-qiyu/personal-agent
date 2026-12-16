"""DeepSeek Harness headless adapter. Let DSH resolve the desktop account."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading

MODELS = ("deepseek-flash", "deepseek-v4-pro")
EFFORTS = ("off", "low", "high", "max")


def desktop():
    return Path(os.getenv("LOCALAPPDATA") or Path.home()/"AppData/Local")/"Programs/DeepSeek Harness/DeepSeek Harness.exe"


def desktop_command(path):
    # Match the shipped dsh.cmd launcher, without passing user text through cmd.exe.
    if path.name.lower() == "dsh.cmd":
        path = path.parents[3]/"DeepSeek Harness.exe" if len(path.parents)>3 else path
    if path.name.lower() != "deepseek harness.exe":
        return None
    archive = path.parent/"resources/app.asar"
    if not path.is_file() or not archive.is_file():
        raise RuntimeError("DeepSeek Harness 桌面组件不完整")
    entry = archive/"dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
    return [str(path), "--expose-internals", str(entry)]


def overlay(options):
    model = options.get("model") or MODELS[0]
    effort = options.get("effort")
    if model not in MODELS or (effort and effort not in EFFORTS):
        raise ValueError("不支持的 DSH 模型或推理强度")
    config = dict(provider="deepseek-account", model=model)
    if effort:
        config["reasoningEffort"] = effort
    # This profile overlay is per invocation, never written into ~/.dsh.
    rows = [dict(id=k, disabled=False) for k in ("credentials", "authorization", "deepseek-account")]
    return rows+[dict(id="agent-default-model", config=config)]


def start(turn, cmd, folder, options, err, env, detached):
    turn.dsh_patch = tempfile.TemporaryDirectory(prefix="pa-dsh-")
    path = Path(turn.dsh_patch.name)/"account.yml"
    try:
        path.write_text(json.dumps(overlay(options)), encoding="utf8")
        prompt = cmd.pop()
        cmd += ["--profile","headless","--patch",str(path),"--json",
                "--permission-mode","workspace-write","--add-dir",str(folder.parent.parent)]
        if turn.expected:
            cmd += ["--session-id", turn.expected]
        # DSH reads the prompt verbatim. No command-line length or quoting limits.
        with tempfile.TemporaryFile() as stream:
            stream.write(prompt.encode("utf8"))
            stream.seek(0)
            turn.proc = subprocess.Popen(cmd+["-"], cwd=folder, stdin=stream, stdout=subprocess.PIPE,
                                         stderr=err, env=env, **detached)
    except BaseException:
        turn.dsh_patch.cleanup()
        raise
    # Retain only session and final events. Intermediate content is private to DSH.
    def drain():
        with turn.proc.stdout as src, turn.log.open("ab") as dst:
            for line in src:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item,dict):
                    continue
                kind = item.get("type")
                if kind in ("session","final","error"):
                    record = dict(type=kind,sessionId=item.get("sessionId"))
                    if kind=="final":
                        reason = item.get("reason")
                        record["reason"] = reason.get("kind") if isinstance(reason,dict) else None
                        record["text"] = item.get("text") if record["reason"]=="completed" else ""
                    if kind=="error":
                        record["code"] = item.get("code")
                    dst.write((json.dumps(record,ensure_ascii=False)+"\n").encode("utf8"))
                    dst.flush()
    turn.dsh_reader = threading.Thread(target=drain,daemon=True)
    turn.dsh_reader.start()


def parse(turn,event):
    kind = event.get("type")
    if kind=="error":
        turn.error = "DSH 调用失败，请检查 DeepSeek Harness 登录、网络和会话状态"
        return
    if kind not in ("session","final"):
        return
    sid = event.get("sessionId")
    if not isinstance(sid,str) or not sid or sid!=(turn.expected or turn.session or sid):
        turn.error = "DSH 会话 ID 缺失或不匹配"
        return
    turn.session = sid
    turn.progress = "DeepSeek 处理中"
    if kind=="final":
        if event.get("reason")!="completed" or not isinstance(event.get("text"),str) or not event["text"].strip():
            turn.error = "DSH 未完成，请检查桌面登录、模型权限和网络"
            return
        turn.reply = event["text"]
        turn.complete = True
        turn.progress = "已完成"
