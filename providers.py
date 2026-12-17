"""Local provider discovery. Room data can select an ID, never a command."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import shutil
import runtime

import adapters
import releases

LABELS = {"codex": "Codex", "agy": "AGY", "claude": "Claude Code", "dsh": "DeepSeek Harness"}
EXTRA = {"workbuddy": "WorkBuddy Code (codebuddy)", "gemini": "Gemini CLI", "opencode": "OpenCode", "copilot": "GitHub Copilot CLI",
         "kimi": "Kimi CLI", "aider": "Aider", "pi": "Pi"}
# Only use non-interactive clients that accept plain text without relaxing tool permissions.
TEXT = {"workbuddy": ["-p", "--output-format", "text", "--strict-mcp-config", "--tools", ""],
        "gemini": ["--output-format", "text"], "opencode": ["run"], "copilot": ["--silent"]}
LOCAL = re.compile(r"local_[a-z][a-z0-9_]{0,23}")
CONFIG = Path.home() / ".config/personal-agent/agents.json"


def profiles():
    """Read the user's fixed argv lists outside the writable room directory."""
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError
        for key, argv in data.items():
            if (not LOCAL.fullmatch(key) or not isinstance(argv, list) or not argv
                    or not all(isinstance(a, str) and "\0" not in a for a in argv)
                    or not Path(argv[0]).is_absolute()
                    or Path(argv[0]).suffix.lower() in (".cmd", ".bat")):
                raise ValueError
        return data
    except FileNotFoundError:
        return {}
    except (ValueError, OSError, RecursionError) as exc:
        raise RuntimeError("请检查 ~/.config/personal-agent/agents.json 的格式和可执行文件路径") from exc


def executable(path):
    try:
        return stat.S_ISREG(Path(path).stat().st_mode) and os.access(path, os.X_OK)
    except OSError:
        return False


def find_extra(provider):
    binary = "codebuddy" if provider == "workbuddy" else provider
    override = os.environ.get(provider.upper() + "_BIN") or os.environ.get(binary.upper() + "_BIN")
    if override:
        path = Path(override)
        return path if path.is_absolute() and executable(path) else None
    paths = [Path(p) for p in os.get_exec_path() if os.path.isabs(p) and Path(p) != Path.cwd()]
    paths.extend([Path.home()/".local/bin", Path.home()/f".{binary}/bin"])
    if runtime.WINDOWS:
        paths.append(Path.home()/"AppData/Roaming/npm")
    for folder in paths:
        if not runtime.WINDOWS and re.match(r"^/mnt/[a-z]/", str(folder)):
            continue
        for suffix in ((".exe", ".cmd") if runtime.WINDOWS else ("",)):
            path = folder/(binary + suffix)
            if executable(path):
                return path


def available_command(provider, path):
    if path.suffix.lower() not in (".cmd", ".bat"):
        return adapters.launch(str(path))
    # Avoid passing room input to cmd.exe through npm shims.
    entries = {"gemini": "@google/gemini-cli/dist/index.js",
               "workbuddy": "@tencent-ai/codebuddy-code/bin/codebuddy"}
    if provider in entries:
        js = path.parent / "node_modules" / entries[provider]
        node = shutil.which("node.exe")
        if node and js.is_file():
            return [node, str(js)]
    raise RuntimeError("请指定原生可执行程序或配置本地适配器")


def text_types():
    """Expose only configured profile names, never commands, to clients."""
    try:
        return [*TEXT, *profiles()]
    except RuntimeError:
        return list(TEXT)


def local_command(provider):
    if provider in TEXT:
        path = find_extra(provider)
        if not path:
            raise RuntimeError(f"未检测到 {provider}")
        return available_command(provider, path) + TEXT[provider]
    argv = profiles().get(provider)
    if not argv or not executable(argv[0]):
        raise RuntimeError(f"{provider} 未配置或程序不可执行，请检查 agents.json")
    return argv


def available():
    """Show candidates without starting CLI processes or exposing local paths."""
    result = []
    for name in releases.PROVIDERS:
        found = any(executable(path) or (path.suffix.lower() == ".py" and path.is_file()) for path, _ in adapters.candidates(name))
        result.append(dict(provider=name, label=LABELS[name], detected=found, native=True))
    for name, label in EXTRA.items():
        path = find_extra(name)
        ready = False
        if path and name in TEXT:
            try:
                available_command(name, path)
                ready = True
            except RuntimeError:
                pass
        result.append(dict(provider=name, label=label, detected=bool(path), native=False, usable=ready))
    warning = ""
    try:
        for name, argv in profiles().items():
            found = executable(argv[0])
            result.append(dict(provider=name, label=name, detected=found, native=False))
    except RuntimeError as exc:
        warning = str(exc)
    for item in result:
        item.setdefault("usable", item["detected"])
    return dict(providers=result, warning=warning)


def external_versions(force=False, exclude=()):
    """Use the same launcher as room members, without any prompt or task flags."""
    for provider in TEXT:
        if provider in exclude:
            continue
        path = find_extra(provider)
        if not path:
            continue
        source = "npm" if path.suffix.lower() in (".cmd", ".bat") else "本机"
        status = "由外部管理更新"
        try:
            command = available_command(provider, path)
            version = adapters.cached_version(path, command, force)
            if not version:
                status = "版本检查失败，请检查本机命令"
        except (OSError, RuntimeError):
            version = None
            status = "检测到程序，但启动入口不可用"
        yield dict(provider=provider, label=EXTRA[provider], version=version or "未知",
                   path=str(path), source=source, status=status, checking=False, runnable=bool(version))
    # A custom command might start a paid task even with --version. Never run it here.
    try:
        configured = profiles()
    except RuntimeError:
        return
    for name, argv in configured.items():
        if name in exclude:
            continue
        yield dict(provider=name, version="未探测", source="自定义", path=argv[0],
                   status="由用户管理更新" if executable(argv[0]) else "程序不可用", checking=False)


def discovered():
    return [p["provider"] for p in available()["providers"] if p["usable"]]


def login_status(provider):
    """Only run explicit checks for native clients. Never return raw account output."""
    if provider not in LABELS:
        raise ValueError("此客户端请在原程序检查登录")
    try:
        binary = adapters.selected(provider)
        result = {"version": binary["version"], "login": "需在原应用确认"}
        checks = {"codex": ["login", "status"], "agy": ["login", "--status"],
                  "claude": ["auth", "status"]}
        if provider in checks:
            probe = subprocess.run(adapters.launch(binary["path"]) + checks[provider],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env=adapters.cli_env(binary["path"]),
                                   timeout=12, **runtime.detached())
            result["login"] = "已登录" if probe.returncode == 0 else "登录未确认"
        return result
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return {"version": "", "login": "无法验证"}


def validate(provider):
    if provider in releases.PROVIDERS:
        adapters.executable(provider)
    elif provider in TEXT or LOCAL.fullmatch(provider):
        local_command(provider)
    else:
        raise ValueError("未知成员类型或仍需配置适配器")
