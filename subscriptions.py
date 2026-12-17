"""Read-only local CLI probes. One sample per provider, never per member."""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from datetime import datetime

import dsh
import adapters
import runtime


def probe(provider, *args):
    cmd = adapters.launch(adapters.executable(provider)) + list(args)
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, encoding="utf8", errors="replace",
                          **runtime.detached()) as process:
        try:
            out, err = process.communicate("", timeout=18)
        except subprocess.TimeoutExpired:
            adapters.terminate({provider: process})
            raise TimeoutError from None
        if process.returncode:
            if re.search(r"sign in|log in|unauthenticated|authentication required", err+out, re.I):
                raise PermissionError
            raise ValueError
        return out


def codex_rpc(method):
    messages = [
        dict(id=1, method="initialize", params=dict(clientInfo=dict(name="personal_agent", version="1.0"))),
        dict(method="initialized", params={}),
        dict(id=2, method=method, params={}),
    ]
    binary = adapters.executable("codex")
    cmd = adapters.launch(binary) + ["app-server"]
    with subprocess.Popen(cmd, env=adapters.cli_env(binary), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, encoding="utf8", errors="replace",
                          **runtime.detached()) as proc:
        expired = threading.Event()

        def timeout():
            expired.set()
            adapters.terminate({"codex": proc})

        timer = threading.Timer(20, timeout)
        timer.start()
        try:
            def send(m):
                proc.stdin.write(json.dumps(m)+"\n")
                proc.stdin.flush()
            send(messages[0])
            for line in proc.stdout:
                item = json.loads(line)
                if item.get("id") == 1:
                    send(messages[1])
                    send(messages[2])
                if item.get("id") == 2:
                    if "error" in item and re.search("401|sign in|login|unauthorized", str(item), re.I):
                        raise PermissionError
                    return item["result"]
        finally:
            timer.cancel()
            timer.join()
            if expired.is_set():
                raise TimeoutError
            if proc.poll() is None:
                proc.stdin.close()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    adapters.terminate({"codex": proc})
    raise ValueError


def window(scope, label, left, reset):
    left = float(left)
    if not math.isfinite(left) or not 0 <= left <= 100:
        raise ValueError
    if isinstance(reset, str) and reset:
        try:
            reset = datetime.fromisoformat(reset.replace("Z", "+00:00")).astimezone().isoformat(timespec="minutes")
        except ValueError:
            reset = None
    if isinstance(reset, (float, int)):
        reset = datetime.fromtimestamp(reset).astimezone().isoformat(timespec="minutes")
    return f"{scope} · {label} 剩余 {left:g}% · 重置 {reset or '未知'}"


def codex_windows(result):
    groups = result.get("rateLimitsByLimitId") or {"codex": result["rateLimits"]}
    for key, group in groups.items():
        for slot in ("primary", "secondary"):
            w = group.get(slot)
            if w and w.get("usedPercent") is not None:
                mins = w.get("windowDurationMins")
                label = {300: "5 小时", 10080: "周"}.get(mins, f"{mins} min" if mins else slot)
                yield window(group.get("limitName") or key, label,
                             100-w["usedPercent"], w.get("resetsAt"))


def agy_windows(text):
    # Python port of Happy Agent parseAntigravityUsage (MIT, see LICENSE).
    for line in text.splitlines():
        cols = [s.strip() for s in line.split("\t")]
        if len(cols) != 4:
            continue
        scope, label, left, reset = cols
        if scope and label and re.fullmatch(r"\d+(?:\.\d+)?%?", left):
            yield window(scope, label, left.rstrip("%"), reset)


def quota(provider):
    try:
        if provider == "codex":
            try:
                data = codex_rpc("account/rateLimits/read")
            except (KeyError, ValueError):
                data = codex_rpc("account/rateLimits/read")
            rows = list(codex_windows(data))
        elif provider == "agy":
            text = probe("agy", "-p", "/usage")
            if re.search("sign in|authentication required", text, re.I):
                raise PermissionError
            rows = list(agy_windows(text))
        else:
            if provider == "workbuddy":
                return "未自动读取 · WorkBuddy 头像 → 设置 → 套餐与积分"
            if provider=="dsh":
                return "未知 · 请在 DeepSeek Harness 查看账户用量"
            if provider != "claude":
                return "未知 · 请在原客户端查看"
            return "未知 · Claude Code 暂无已验证的只读额度源"
        return "\n".join(rows) or "未知 · 未返回可识别的额度窗口"
    except PermissionError:
        return "未知 · 请检查登录"
    except TimeoutError:
        return "未知 · 查询超时"
    except RuntimeError:
        return "未知 · CLI 不可用"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return "未知 · 查询失败或格式不兼容"


def report(team):
    rows = {}
    def sample(provider):
        rows[provider] = quota(provider)
    workers = [threading.Thread(target=sample, args=(p,)) for p in dict.fromkeys(team.values())]
    for t in workers:
        t.start()
    for t in workers:
        t.join()
    lines = [time.strftime("%Y-%m-%d %H:%M:%S") + " · 本机 CLI 额度快照"]
    for provider in dict.fromkeys(team.values()):
        members = ", ".join(n for n, p in team.items() if p == provider)
        title = provider if members == provider else f"{provider} ({members})"
        lines.append(f"{title}\n{rows.get(provider, '未知')}")
    return "\n".join(lines)


def models(provider):
    try:
        if provider == "dsh":
            return list(dsh.MODELS)
        if provider == "claude":
            return ["sonnet", "opus", "haiku"]
        if provider == "agy":
            return [s.split("\t")[0] for s in probe("agy", "models").splitlines() if "\t" in s]
        path = Path(os.getenv("CODEX_HOME") or Path.home()/".codex")/"models_cache.json"
        return [m["slug"] for m in json.loads(path.read_text(encoding="utf8"))["models"]
                if m.get("visibility") != "hide"]
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        return []


LEVELS = {"dsh": " ".join(dsh.EFFORTS), "codex": "none minimal low medium high xhigh max ultra",
          "agy": "none low medium high xhigh max", "claude": "low medium high xhigh max"}


def catalog(provider):
    choices = {}
    source = "本地候选，账号权限未确认"
    if provider == "codex":
        try:
            for item in codex_rpc("model/list")["data"]:
                if not item.get("hidden"):
                    choices[item["id"]] = [r["reasoningEffort"] for r in item.get("supportedReasoningEfforts", [])
                                           if r.get("reasoningEffort") in LEVELS[provider].split()]
            if choices:
                source = "当前 Codex CLI 返回的模型"
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
            choices.clear()
    if not choices:
        choices = {m: [] for m in models(provider)}
    try:
        binary = adapters.selected(provider)
        source += " · " + binary["version"] + " · " + binary["source"]
    except RuntimeError:
        source += " · CLI 未找到"
    return {"source": source, "choices": {"default": [], **choices}, "levels": LEVELS[provider].split()}
